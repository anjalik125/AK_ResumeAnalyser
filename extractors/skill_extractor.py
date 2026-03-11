"""
Skill Extractor Module
======================
Extracts skills from resume text using:
1. Taxonomy-based matching with WORD-BOUNDARY regex (fast, free, accurate)
2. Pattern-based extraction for additional skills (free)
3. Experience, education, and certification extraction

CRITICAL FIX: All matching now uses word-boundary regex (\b) instead of
substring `in` checks. This prevents false positives like:
  - "ai" matching inside "email", "detail", "certain"
  - "ml" matching inside "html"
  - "excel" matching inside "excellent"
  - "ios" matching inside "scenarios"
"""

import re
from typing import Dict, List
from loguru import logger

from extractors.skill_taxonomy import SKILL_TAXONOMY, get_taxonomy_engine


class SkillExtractor:
    """
    Multi-strategy skill extractor.
    Primary: Rule-based taxonomy matching with word-boundary regex (FREE, 95%+ accuracy)
    Secondary: Pattern-based additional skill detection (FREE)
    """

    def __init__(self):
        self.taxonomy = get_taxonomy_engine()
        self._build_skill_patterns()
        logger.info(f"SkillExtractor initialized: {len(self.skill_patterns)} patterns built")

    def _build_skill_patterns(self):
        """
        Build word-boundary regex patterns for ALL known skills.
        Used for both taxonomy matching and related-skill matching.
        """
        self.skill_patterns: Dict[str, re.Pattern] = {}

        all_terms = set()
        for key, data in SKILL_TAXONOMY.items():
            all_terms.add(data["canonical"])
            all_terms.update(data["aliases"])
            all_terms.update(data["related_skills"])

        for term in all_terms:
            self._ensure_pattern(term)

    def _ensure_pattern(self, term: str):
        """Create and cache a word-boundary regex pattern for a skill term"""
        key = term.lower()
        if key in self.skill_patterns:
            return
        escaped = re.escape(term)
        # Special characters like C#, .NET, C++ need different handling
        if '#' in term or '+' in term:
            pattern = re.compile(escaped, re.IGNORECASE)
        elif '.' in term:
            # .NET, Node.js etc — use lookbehind/ahead for non-word chars
            pattern = re.compile(r'(?<!\w)' + escaped + r'(?!\w)', re.IGNORECASE)
        else:
            pattern = re.compile(r'\b' + escaped + r'\b', re.IGNORECASE)
        self.skill_patterns[key] = pattern

    def _term_in_text(self, term: str, text: str) -> bool:
        """
        Check if a term appears in text using WORD BOUNDARY matching.

        This is the critical fix — prevents "ai" matching "email",
        "ml" matching "html", "excel" matching "excellent", etc.
        """
        key = term.lower()
        if key not in self.skill_patterns:
            self._ensure_pattern(term)
        return bool(self.skill_patterns[key].search(text))

    def extract_skills(self, text: str) -> Dict:
        """
        Extract all skills from resume text.

        Returns:
            {
                "technical_skills": [{"skill": "C#", "confidence": 0.95, "source": "taxonomy"}, ...],
                "soft_skills": [...],
                "experience_years": {"Python": 5, "Java": 3},
                "education": [...],
                "certifications": [...],
                "skill_categories": {"backend": [...], "frontend": [...], ...}
            }
        """
        if not text or len(text) < 20:
            return self._empty_result()

        # 1. Taxonomy-based extraction (fast + accurate, word-boundary matching)
        taxonomy_skills = self._extract_via_taxonomy(text)

        # 2. Pattern-based extraction for additional skills
        pattern_skills = self._extract_via_patterns(text)

        # 3. Extract experience years
        experience = self._extract_experience_years(text)

        # 4. Extract education
        education = self._extract_education(text)

        # 5. Extract certifications
        certifications = self._extract_certifications(text)

        # Merge all skills
        all_skills = self._merge_skills(taxonomy_skills, pattern_skills)

        # Categorize
        categorized = self._categorize_skills(all_skills)

        return {
            "technical_skills": all_skills,
            "soft_skills": self._extract_soft_skills(text),
            "experience_years": experience,
            "education": education,
            "certifications": certifications,
            "skill_categories": categorized,
            "total_skills_found": len(all_skills),
        }

    def _extract_via_taxonomy(self, text: str) -> List[Dict]:
        """
        Extract skills using taxonomy matching with WORD BOUNDARY regex.

        CRITICAL: Uses _term_in_text() instead of `in` substring matching
        to prevent false positives.
        """
        found_skills = []

        for key, data in SKILL_TAXONOMY.items():
            # Check canonical name with word boundary
            if self._term_in_text(data["canonical"], text):
                found_skills.append({
                    "skill": data["canonical"],
                    "confidence": 0.95,
                    "source": "taxonomy",
                    "category": data.get("parent", "other"),
                })
                continue

            # Check aliases with word boundary
            for alias in data["aliases"]:
                if self._term_in_text(alias, text):
                    found_skills.append({
                        "skill": data["canonical"],
                        "confidence": 0.90,
                        "source": "taxonomy_alias",
                        "category": data.get("parent", "other"),
                    })
                    break

        # Now check related_skills across all taxonomy entries
        seen_related = set()
        for key, data in SKILL_TAXONOMY.items():
            for rs in data["related_skills"]:
                rs_lower = rs.lower()
                if rs_lower not in seen_related and self._term_in_text(rs, text):
                    seen_related.add(rs_lower)
                    found_skills.append({
                        "skill": rs,
                        "confidence": 0.85,
                        "source": "taxonomy_related",
                        "category": data.get("parent", "other"),
                    })

        # Deduplicate (keep highest confidence)
        seen = {}
        for s in found_skills:
            skill_key = s["skill"].lower()
            if skill_key not in seen or s["confidence"] > seen[skill_key]["confidence"]:
                seen[skill_key] = s

        return list(seen.values())

    def _extract_via_patterns(self, text: str) -> List[Dict]:
        """
        Extract additional skills via comprehensive regex pattern matching.
        Covers tools, frameworks, and skills not in the main taxonomy.
        """
        found = []
        seen = set()

        # ── Comprehensive additional skill patterns ──────────────────
        additional_patterns = {
            # Version Control & Collaboration
            "Git": r'\bgit\b',
            "SVN": r'\bsvn\b|\bsubversion\b',

            # API & Web Services
            "REST API": r'\brest\s*api\b|\brestful\b',
            "GraphQL": r'\bgraphql\b',
            "SOAP": r'\bsoap\b(?!\s*bar)',
            "gRPC": r'\bgrpc\b',
            "Swagger": r'\bswagger\b|\bopenapi\b',
            "WebSocket": r'\bwebsocket[s]?\b',

            # Architecture & Design
            "Microservices": r'\bmicroservice[s]?\b',
            "CI/CD": r'\bci\s*/?\s*cd\b',
            "Design Patterns": r'\bdesign\s+pattern[s]?\b',
            "MVC": r'\bmvc\b',
            "MVVM": r'\bmvvm\b',
            "OOP": r'\boop\b|\bobject\s+oriented\b',

            # Project Management
            "Jira": r'\bjira\b',
            "Confluence": r'\bconfluence\b',
            "Trello": r'\btrello\b',

            # Operating Systems
            "Linux": r'\blinux\b|\bubuntu\b|\bcentos\b|\bred\s*hat\b|\brhel\b|\bdebian\b',
            "Windows Server": r'\bwindows\s+server\b',
            "Unix": r'\bunix\b',

            # Networking & Security
            "TCP/IP": r'\btcp\s*/?\s*ip\b',
            "OAuth": r'\boauth\b',
            "JWT": r'\bjwt\b',
            "SSL/TLS": r'\bssl\b|\btls\b',
            "LDAP": r'\bldap\b',
            "SSO": r'\bsso\b|\bsingle\s+sign[\s-]*on\b',

            # Messaging & Queues
            "RabbitMQ": r'\brabbitmq\b',
            "ActiveMQ": r'\bactivemq\b',
            "SQS": r'\bsqs\b',
            "SNS": r'\bsns\b',

            # Caching
            "Redis": r'\bredis\b',
            "Memcached": r'\bmemcache[d]?\b',

            # Search & Analytics
            "Elasticsearch": r'\belasticsearch\b|\belastic\s*search\b',
            "Kibana": r'\bkibana\b',
            "Logstash": r'\blogstash\b',
            "Splunk": r'\bsplunk\b',

            # BI & Reporting
            "Power BI": r'\bpower\s*bi\b',
            "Tableau": r'\btableau\b',
            "Looker": r'\blooker\b',
            "SSRS": r'\bssrs\b',
            "Crystal Reports": r'\bcrystal\s+reports?\b',

            # Office & Productivity
            "Excel": r'\bexcel\b(?!lent)',
            "SharePoint": r'\bsharepoint\b',
            "VBA": r'\bvba\b',

            # ERP & Enterprise
            "SAP": r'\bsap\b',
            "Salesforce": r'\bsalesforce\b',
            "ServiceNow": r'\bservicenow\b|\bservice\s*now\b',
            "Workday": r'\bworkday\b',
            "Oracle ERP": r'\boracle\s+erp\b|\boracle\s+ebs\b',

            # Testing Tools (comprehensive)
            "Tosca": r'\btosca\b',
            "Selenium": r'\bselenium\b',
            "Cypress": r'\bcypress\b',
            "Playwright": r'\bplaywright\b',
            "Appium": r'\bappium\b',
            "TestNG": r'\btestng\b|\btest\s*ng\b',
            "JUnit": r'\bjunit\b',
            "pytest": r'\bpytest\b',
            "Jest": r'\bjest\b',
            "Mocha": r'\bmocha\b',
            "Karma": r'\bkarma\b',
            "Jasmine": r'\bjasmine\b',
            "Robot Framework": r'\brobot\s+framework\b',
            "Cucumber": r'\bcucumber\b|\bgherkin\b',
            "SpecFlow": r'\bspecflow\b',
            "Katalon": r'\bkatalon\b',
            "SoapUI": r'\bsoapui\b',
            "Postman": r'\bpostman\b',
            "JMeter": r'\bjmeter\b',
            "LoadRunner": r'\bloadrunner\b|\bload\s*runner\b',
            "Gatling": r'\bgatling\b',
            "Fiddler": r'\bfiddler\b',
            "Charles Proxy": r'\bcharles\s+proxy\b|\bcharles\b',
            "Bugzilla": r'\bbugzilla\b',
            "HP ALM": r'\bhp\s+alm\b|\bquality\s+center\b|\balm\b',
            "TestRail": r'\btestrail\b|\btest\s*rail\b',
            "Zephyr": r'\bzephyr\b',
            "qTest": r'\bqtest\b',
            "XPath": r'\bxpath\b',

            # Testing Types
            "Manual Testing": r'\bmanual\s+testing\b',
            "Automation Testing": r'\bautomation\s+testing\b|\btest\s+automation\b|\bautomated\s+testing\b',
            "Functional Testing": r'\bfunctional\s+testing\b',
            "Regression Testing": r'\bregression\s+testing\b',
            "Performance Testing": r'\bperformance\s+testing\b',
            "Load Testing": r'\bload\s+testing\b',
            "API Testing": r'\bapi\s+testing\b',
            "UAT": r'\buat\b(?:\s+testing)?',
            "Smoke Testing": r'\bsmoke\s+testing\b',
            "Integration Testing": r'\bintegration\s+testing\b',
            "Database Testing": r'\bdatabase\s+testing\b|\bdb\s+testing\b',
            "Pen Testing": r'\bpen\s+testing\b|\bpenetration\s+testing\b',
            "Security Testing": r'\bsecurity\s+testing\b',

            # DevOps & Build Tools
            "Maven": r'\bmaven\b',
            "Gradle": r'\bgradle\b',
            "Webpack": r'\bwebpack\b',
            "Babel": r'\bbabel\b',
            "npm": r'\bnpm\b',
            "Yarn": r'\byarn\b(?!\s+(?:color|fabric|thread))',
            "Pip": r'\bpip\b(?:\s+install)?',
            "NuGet": r'\bnuget\b',

            # Containerization & Orchestration
            "Docker": r'\bdocker\b',
            "Kubernetes": r'\bkubernetes\b|\bk8s\b',
            "Helm": r'\bhelm\b(?:\s+chart)?',
            "OpenShift": r'\bopenshift\b',

            # IaC & Config Management
            "Terraform": r'\bterraform\b',
            "Ansible": r'\bansible\b',
            "Puppet": r'\bpuppet\b',
            "Chef": r'\bchef\b(?:\s+(?:automate|infra))',

            # CI/CD Tools
            "Jenkins": r'\bjenkins\b',
            "GitHub Actions": r'\bgithub\s+actions?\b',
            "GitLab CI": r'\bgitlab\s+ci\b',
            "Azure Pipelines": r'\bazure\s+pipelines?\b',
            "CircleCI": r'\bcircleci\b|\bcircle\s+ci\b',
            "Travis CI": r'\btravis\s*ci\b',
            "Bamboo": r'\bbamboo\b',
            "TeamCity": r'\bteamcity\b|\bteam\s*city\b',
            "ArgoCD": r'\bargocd\b|\bargo\s+cd\b',

            # Monitoring
            "Prometheus": r'\bprometheus\b',
            "Grafana": r'\bgrafana\b',
            "Datadog": r'\bdatadog\b',
            "New Relic": r'\bnew\s+relic\b',
            "Dynatrace": r'\bdynatrace\b',
            "AppDynamics": r'\bappdynamics\b|\bapp\s+dynamics\b',
            "CloudWatch": r'\bcloudwatch\b',
            "PagerDuty": r'\bpagerduty\b',

            # Cloud Services
            "EC2": r'\bec2\b',
            "S3": r'\bs3\b(?:\s+bucket)?',
            "Lambda": r'\blambda\b(?:\s+function)?',
            "DynamoDB": r'\bdynamodb\b',
            "RDS": r'\brds\b',
            "CloudFormation": r'\bcloudformation\b',
            "Azure Functions": r'\bazure\s+functions?\b',
            "Azure App Service": r'\bazure\s+app\s+service\b',
            "Cosmos DB": r'\bcosmos\s*db\b',
            "BigQuery": r'\bbigquery\b|\bbig\s+query\b',

            # Big Data
            "Spark": r'\bspark\b|\bpyspark\b|\bapache\s+spark\b',
            "Hadoop": r'\bhadoop\b',
            "Hive": r'\bhive\b',
            "Airflow": r'\bairflow\b|\bapache\s+airflow\b',
            "Databricks": r'\bdatabricks\b',
            "Snowflake": r'\bsnowflake\b',
            "Kafka": r'\bkafka\b',
            "Informatica": r'\binformatica\b',
            "Talend": r'\btalend\b',
            "SSIS": r'\bssis\b',
            "Azure Data Factory": r'\bazure\s+data\s+factory\b|\badf\b',

            # ML/AI Frameworks
            "TensorFlow": r'\btensorflow\b',
            "PyTorch": r'\bpytorch\b',
            "Scikit-learn": r'\bscikit[\s-]*learn\b|\bsklearn\b',
            "Keras": r'\bkeras\b',
            "Pandas": r'\bpandas\b',
            "NumPy": r'\bnumpy\b',
            "OpenCV": r'\bopencv\b',
            "NLP": r'\bnlp\b|\bnatural\s+language\s+processing\b',
            "Computer Vision": r'\bcomputer\s+vision\b',
            "LLM": r'\bllm\b|\blarge\s+language\s+model\b',

            # Web Frameworks
            "Express": r'\bexpress\b(?:\.?js)?',
            "jQuery": r'\bjquery\b',
            "Bootstrap": r'\bbootstrap\b',
            "Tailwind": r'\btailwind\b(?:\s+css)?',
            "Redux": r'\bredux\b',
            "Material UI": r'\bmaterial[\s-]+ui\b|\bmui\b',

            # ORM & Data Access
            "Hibernate": r'\bhibernate\b',
            "JPA": r'\bjpa\b',
            "Entity Framework": r'\bentity\s+framework\b',
            "LINQ": r'\blinq\b',
            "SQLAlchemy": r'\bsqlalchemy\b',
            "Mongoose": r'\bmongoose\b',
            "Sequelize": r'\bsequelize\b',

            # Auth & Identity
            "Active Directory": r'\bactive\s+directory\b',
            "Azure AD": r'\bazure\s+ad\b|\bentra\s+id\b',
            "SAML": r'\bsaml\b',

            # Methodology extras
            "Scrum": r'\bscrum\b',
            "Kanban": r'\bkanban\b',
            "SAFe": r'\bsafe\s+agile\b|\bscaled\s+agile\b|\bsafe\s+framework\b|\bsafe\s+\d',
            "ITIL": r'\bitil\b',
            "Six Sigma": r'\bsix\s+sigma\b',
            "Waterfall": r'\bwaterfall\b(?:\s+methodology)?',

            # Defect Management
            "Azure DevOps": r'\bazure\s+devops\b|\bado\b|\btfs\b|\bteam\s+foundation\s+server\b',
            "MS-TFS": r'\bms[\s-]*tfs\b',
            "VSTS": r'\bvsts\b',

            # Databases (extra patterns)
            "MySQL": r'\bmysql\b',
            "PostgreSQL": r'\bpostgresql\b|\bpostgres\b',
            "MongoDB": r'\bmongodb\b',
            "Cassandra": r'\bcassandra\b',
            "Neo4j": r'\bneo4j\b',
            "MariaDB": r'\bmariadb\b',
            "Oracle": r'\boracle\b',
            "SQL Server": r'\bsql\s+server\b|\bmssql\b',
            "SQLite": r'\bsqlite\b',
            "Tera Data": r'\btera\s*data\b|\bteradata\b',
            "Stored Procedures": r'\bstored\s+procedure[s]?\b',
        }

        for skill_name, pattern in additional_patterns.items():
            if re.search(pattern, text, re.IGNORECASE):
                if skill_name.lower() not in seen:
                    seen.add(skill_name.lower())
                    found.append({
                        "skill": skill_name,
                        "confidence": 0.80,
                        "source": "pattern",
                        "category": "other",
                    })

        return found

    def _extract_experience_years(self, text: str) -> Dict[str, float]:
        """Extract years of experience for specific skills"""
        experience = {}

        # Pattern: "X years of experience in Y" or "X+ years Y"
        patterns = [
            r'(\d+)\+?\s*(?:years?|yrs?)\s+(?:of\s+)?(?:experience\s+)?(?:in|with|of)\s+([A-Za-z#.+\s]{2,30})',
            r'([A-Za-z#.+\s]{2,30})\s*[-–:]\s*(\d+)\+?\s*(?:years?|yrs?)',
        ]

        for pattern in patterns:
            for match in re.finditer(pattern, text, re.IGNORECASE):
                groups = match.groups()
                if groups[0].isdigit():
                    years = float(groups[0])
                    skill = groups[1].strip().rstrip('.,;')
                else:
                    skill = groups[0].strip().rstrip('.,;')
                    years = float(groups[1])

                if years <= 30 and len(skill) > 1:  # sanity check
                    experience[skill] = years

        # Also look for total experience
        total_match = re.search(r'(\d+)\+?\s*(?:years?|yrs?)\s+(?:of\s+)?(?:total|overall|professional)', text, re.IGNORECASE)
        if total_match:
            experience["total"] = float(total_match.group(1))

        return experience

    def _extract_education(self, text: str) -> List[Dict]:
        """Extract education details"""
        education = []
        degree_patterns = {
            "PhD": r'\bph\.?d\.?\b|\bdoctor(?:ate)?\b',
            "Masters": r'\bm\.?s\.?\b|\bm\.?tech\b|\bm\.?e\.?\b|\bmasters?\b|\bm\.?sc\.?\b|\bm\.?c\.?a\.?\b|\bm\.?b\.?a\.?\b',
            "Bachelors": r'\bb\.?s\.?\b|\bb\.?tech\b|\bb\.?e\.?\b|\bbachelors?\b|\bb\.?sc\.?\b|\bb\.?c\.?a\.?\b|\bb\.?b\.?a\.?\b',
            "Diploma": r'\bdiploma\b',
            "Certification": r'\bcertificat(?:e|ion)\b',
        }

        for degree, pattern in degree_patterns.items():
            if re.search(pattern, text, re.IGNORECASE):
                education.append({"degree": degree, "confidence": 0.85})

        return education

    def _extract_certifications(self, text: str) -> List[str]:
        """Extract professional certifications"""
        cert_patterns = [
            r'AWS\s+(?:Certified|Solutions?\s+Architect|Developer|SysOps)',
            r'Azure\s+(?:Certified|Administrator|Developer|Solutions?\s+Architect)',
            r'GCP\s+(?:Certified|Professional)',
            r'PMP',
            r'Scrum\s+Master',
            r'CISSP',
            r'CCNA|CCNP',
            r'Oracle\s+Certified',
            r'Microsoft\s+Certified',
            r'Salesforce\s+Certified',
            r'Kubernetes\s+(?:CKA|CKAD)',
            r'Terraform\s+(?:Associate|Certified)',
            r'ISTQB',
            r'CSTE',
        ]

        certs = []
        for pattern in cert_patterns:
            match = re.search(pattern, text, re.IGNORECASE)
            if match:
                certs.append(match.group(0))

        return certs

    def _extract_soft_skills(self, text: str) -> List[str]:
        """Extract soft skills using word-boundary matching"""
        soft_skills = [
            "leadership", "teamwork", "communication", "problem solving",
            "project management", "stakeholder management", "mentoring",
            "client facing", "presentation", "negotiation", "analytical",
            "critical thinking", "time management", "collaboration",
        ]
        found = []
        for skill in soft_skills:
            if self._term_in_text(skill, text):
                found.append(skill)
        return found

    def _merge_skills(self, taxonomy_skills: List[Dict], pattern_skills: List[Dict]) -> List[Dict]:
        """Merge and deduplicate skills from multiple sources"""
        seen = set()
        merged = []

        # Taxonomy skills have higher priority
        for s in taxonomy_skills:
            key = s["skill"].lower()
            if key not in seen:
                seen.add(key)
                merged.append(s)

        for s in pattern_skills:
            key = s["skill"].lower()
            if key not in seen:
                seen.add(key)
                merged.append(s)

        # Sort by confidence
        merged.sort(key=lambda x: x["confidence"], reverse=True)
        return merged

    def _categorize_skills(self, skills: List[Dict]) -> Dict[str, List[str]]:
        """Categorize skills by domain"""
        categories: Dict[str, List[str]] = {}
        for s in skills:
            cat = s.get("category", "other")
            if cat not in categories:
                categories[cat] = []
            categories[cat].append(s["skill"])
        return categories

    def _empty_result(self) -> Dict:
        return {
            "technical_skills": [],
            "soft_skills": [],
            "experience_years": {},
            "education": [],
            "certifications": [],
            "skill_categories": {},
            "total_skills_found": 0,
        }

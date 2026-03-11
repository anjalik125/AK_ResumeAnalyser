"""
Resume Parser Module
====================
Extracts text from PDF and DOCX resumes.
Handles corrupt files gracefully for production reliability.
"""

import os
import re
from pathlib import Path
from typing import Dict, Optional, List
from loguru import logger


def parse_pdf(file_path: str) -> str:
    """Extract text from PDF using pdfplumber (better than PyPDF2 for tables)"""
    try:
        import pdfplumber
        text_parts = []
        with pdfplumber.open(file_path) as pdf:
            for page in pdf.pages:
                page_text = page.extract_text()
                if page_text:
                    text_parts.append(page_text)
                # Also extract tables
                tables = page.extract_tables()
                for table in tables:
                    for row in table:
                        if row:
                            row_text = " | ".join([str(cell) if cell else "" for cell in row])
                            text_parts.append(row_text)
        return "\n".join(text_parts)
    except Exception as e:
        logger.warning(f"pdfplumber failed for {file_path}: {e}, falling back to PyPDF2")
        return _parse_pdf_fallback(file_path)


def _parse_pdf_fallback(file_path: str) -> str:
    """Fallback PDF parser using PyPDF2"""
    try:
        from PyPDF2 import PdfReader
        reader = PdfReader(file_path)
        text_parts = []
        for page in reader.pages:
            text = page.extract_text()
            if text:
                text_parts.append(text)
        return "\n".join(text_parts)
    except Exception as e:
        logger.error(f"Both PDF parsers failed for {file_path}: {e}")
        return ""


def parse_doc(file_path: str) -> str:
    """Extract text from legacy .doc files using Windows COM automation"""
    try:
        import win32com.client
        import pythoncom
        import os

        pythoncom.CoInitialize()
        word = win32com.client.Dispatch("Word.Application")
        word.Visible = False
        abs_path = os.path.abspath(file_path)
        doc = word.Documents.Open(abs_path, ReadOnly=True)
        text = doc.Content.Text
        doc.Close(False)
        word.Quit()
        pythoncom.CoUninitialize()
        return text.strip()
    except Exception as e:
        logger.error(f"DOC (COM) parsing failed for {file_path}: {e}")
        # Fallback: try python-docx anyway (works for some .doc files)
        return parse_docx(file_path)


def parse_docx(file_path: str) -> str:
    """Extract text from DOCX"""
    try:
        from docx import Document
        doc = Document(file_path)
        text_parts = []

        # Extract paragraphs
        for para in doc.paragraphs:
            if para.text.strip():
                text_parts.append(para.text.strip())

        # Extract tables
        for table in doc.tables:
            for row in table.rows:
                row_text = " | ".join([cell.text.strip() for cell in row.cells if cell.text.strip()])
                if row_text:
                    text_parts.append(row_text)

        return "\n".join(text_parts)
    except Exception as e:
        logger.error(f"DOCX parsing failed for {file_path}: {e}")
        return ""


def parse_txt(file_path: str) -> str:
    """Extract text from plain text files"""
    try:
        with open(file_path, "r", encoding="utf-8", errors="ignore") as f:
            return f.read()
    except Exception as e:
        logger.error(f"TXT parsing failed for {file_path}: {e}")
        return ""


def parse_resume(file_path: str, original_filename: str = None) -> Dict:
    """
    Parse a resume file and return structured data.

    Args:
        file_path: path to the file on disk
        original_filename: original blob/upload filename (for name extraction)

    Returns:
        {
            "file_path": str,
            "file_name": str,
            "raw_text": str,
            "candidate_name": str | None,
            "email": str | None,
            "phone": str | None,
            "text_length": int,
            "parse_success": bool,
        }
    """
    file_path = str(file_path)
    ext = Path(file_path).suffix.lower()
    file_name = Path(original_filename or file_path).stem

    # Parse based on extension
    if ext == ".pdf":
        raw_text = parse_pdf(file_path)
    elif ext == ".docx":
        raw_text = parse_docx(file_path)
    elif ext == ".doc":
        raw_text = parse_doc(file_path)
    elif ext == ".txt":
        raw_text = parse_txt(file_path)
    else:
        logger.warning(f"Unsupported file type: {ext} for {file_path}")
        raw_text = ""

    # Extract name from ORIGINAL text (before cleaning removes newlines)
    candidate_name = _extract_name(raw_text, file_name)

    # Clean the text
    raw_text = _clean_text(raw_text)

    # Extract contact info from cleaned text
    email = _extract_email(raw_text)
    phone = _extract_phone(raw_text)

    return {
        "file_path": file_path,
        "file_name": file_name,
        "raw_text": raw_text,
        "candidate_name": candidate_name,
        "email": email,
        "phone": phone,
        "text_length": len(raw_text),
        "parse_success": len(raw_text) > 50,
    }


def _clean_text(text: str) -> str:
    """Clean extracted text"""
    if not text:
        return ""
    # Normalize whitespace
    text = re.sub(r'\s+', ' ', text)
    # Remove excessive special characters
    text = re.sub(r'[^\w\s@.+\-/#()|,;:&]', ' ', text)
    # Normalize multiple spaces
    text = re.sub(r' +', ' ', text)
    return text.strip()


# ── Module-level name helpers (shared by _extract_name and _extract_name_after_label) ──

_NON_NAME_WORDS = {
    'resume', 'curriculum', 'objective', 'summary', 'profile', 'vitae',
    'experience', 'education', 'skills', 'contact', 'address', 'about',
    'phone', 'email', 'tel', 'mob', 'mobile', 'http', 'www',
    'joining', 'date', 'senior', 'junior', 'lead', 'manager',
    'consultant', 'analyst', 'engineer', 'developer', 'architect',
    'director', 'associate', 'specialist', 'professional', 'advisory',
    'services', 'windows', 'technical', 'cloud', 'exadata', 'relevant',
    'designed', 'developed', 'managed', 'proficient', 'overall', 'over', 'all',
    'and', 'the', 'for', 'with', 'from', 'that', 'this', 'have',
    'a', 'an', 'in', 'on', 'at', 'of', 'to', 'my', 'i', 'am',
    'platforms', 'administration', 'support', 'server', 'data',
    'virtualization', 'automation', 'business', 'testing', 'framework',
    'set', 'skill', 'position', 'challenging', 'career', 'seeking',
    'results', 'functional', 'leveraging', 'strategies', 'actions',
    'showcasing', 'leadership', 'mainframe', 'configuration',
    'tosca', 'java', 'python', 'angular', 'react', 'sql', 'dotnet',
    'certified', 'technology', 'solutions', 'information',
    'quality', 'management', 'tools', 'jira', 'agile', 'scrum',
    'project', 'program', 'product', 'team', 'software', 'hardware',
    'network', 'database', 'system', 'application', 'web', 'design',
    'implementation', 'deployment', 'integration', 'analysis',
    'enthusiastic', 'motivated', 'passionate', 'dedicated', 'dynamic',
    'innovative', 'creative', 'responsible', 'organized', 'detail',
    'oriented', 'driven', 'focused', 'experienced', 'skilled',
    # Academic / degree words
    'bachelor', 'master', 'degree', 'diploma', 'university', 'college',
    'engineering', 'science', 'arts', 'commerce', 'school', 'institute',
    # ERP / technology brand names
    'sap', 'oracle', 'salesforce', 'aws', 'azure', 'gcp', 'fi', 'co',
    'general', 'ledger', 'module', 'erp', 'crm', 'hcm', 'abap',
    # More generic words that appear in resume text
    'strong', 'ability', 'knowledge', 'understanding', 'excellent',
    'good', 'hands', 'years', 'months', 'current', 'previous',
    'worked', 'working', 'responsible', 'involved', 'including',
    'using', 'based', 'various', 'multiple', 'different',
}


def _is_likely_name(candidate: str) -> bool:
    """Check if a string looks like a person's name"""
    words = candidate.split()
    if not (2 <= len(words) <= 5):
        return False
    # All words should be alphabetic (allow single . for initials)
    for w in words:
        clean = w.rstrip('.')
        if not clean.isalpha():
            return False
    # At least 2 words must NOT be in the non-name list
    real_name_words = [w for w in words if w.lower().rstrip('.') not in _NON_NAME_WORDS]
    if len(real_name_words) < 2:
        return False
    # At least one word must be longer than 1 letter (reject all-initials like "B. M. S.")
    substantial_words = [w for w in words if len(w.rstrip('.')) > 1]
    if len(substantial_words) < 1:
        return False
    # Each word should be reasonably short (names rarely > 15 chars)
    if any(len(w) > 15 for w in words):
        return False
    return True


def _to_title_case(name: str) -> str:
    """Convert ALL CAPS or all lower to Title Case"""
    if name == name.upper() or name == name.lower():
        return ' '.join(w.capitalize() for w in name.split())
    return name


def _extract_name(text: str, file_name: str) -> Optional[str]:
    """
    Extract candidate name using multiple strategies:
    1. First lines of resume (most common — name is on line 0-3)
    2. Regex patterns for common name formats
    3. Email prefix as hint
    4. File name parsing as fallback
    """
    if not text:
        return _name_from_filename(file_name)

    # ── Strategy 1: First few lines (newlines preserved) ──
    lines = text.split('\n')
    single_word_candidate = None  # Track single-word name from early lines

    for idx, line in enumerate(lines[:10]):
        line = line.strip()
        if not line or len(line) < 3:
            continue

        # Clean the line: strip email, phone, titles, trailing roles
        cleaned = _clean_name_line(line)
        if not cleaned or len(cleaned) < 3:
            continue

        # Check "Label: Name" patterns first
        name_after_label = _extract_name_after_label(line)
        if name_after_label and _is_likely_name(name_after_label):
            return _to_title_case(name_after_label)

        # Skip lines that start with a non-name word
        first_word = cleaned.split()[0].lower().rstrip('.,')
        if first_word in _NON_NAME_WORDS:
            continue

        # Check if the cleaned line looks like a name
        if _is_likely_name(cleaned):
            return _to_title_case(cleaned)

        # Check: ALL CAPS name (e.g., "AMISHA SHUKLA")
        caps_match = re.match(r'^([A-Z][A-Z.\s]+)$', cleaned)
        if caps_match:
            parts = caps_match.group(1).split()
            if _is_likely_name(' '.join(parts)):
                return _to_title_case(' '.join(parts))

        # Check: Name followed by extra text (e.g., "Shubhi Dixit Relevant Experience")
        # Try taking just the first 2-3 words
        words = cleaned.split()
        for n_words in [3, 2]:
            if len(words) > n_words:
                candidate = ' '.join(words[:n_words])
                if _is_likely_name(candidate):
                    return _to_title_case(candidate)

        # Remember single-word candidates from early lines (e.g., "ARUN")
        if (idx < 5 and single_word_candidate is None
                and len(words) == 1 and len(words[0]) >= 3
                and words[0].rstrip('.').isalpha()
                and words[0].lower() not in _NON_NAME_WORDS):
            single_word_candidate = words[0]

    # ── Strategy 1b: Single-word name from early lines ──
    if single_word_candidate:
        fn_name = _name_from_filename(file_name)
        if fn_name and len(fn_name.split()) >= 2:
            return fn_name
        return _to_title_case(single_word_candidate)

    # ── Strategy 2: Regex on raw text ──
    text_head = text[:800]
    # "Name: John Smith" or "Biography: Arun K Sajeev"
    name_patterns = [
        r'(?:name|biography)\s*[:\-]\s*([A-Z][a-z]+(?:\s+[A-Z]\.?\s*)?(?:\s+[A-Z][a-z]+){1,3})',
    ]
    for pattern in name_patterns:
        match = re.search(pattern, text_head, re.IGNORECASE)
        if match:
            result = match.group(1).strip()
            if _is_likely_name(result):
                return _to_title_case(result)

    # ── Strategy 3: Filename fallback ──
    return _name_from_filename(file_name)


def _extract_name_after_label(line: str) -> Optional[str]:
    """Extract name from lines like 'Biography: Arun K Sajeev' or 'Contact Shruti Khattar'"""
    # Extract the part after the label first
    label_match = re.match(r'(?:biography|contact|name)[:\s]+(.+)', line, re.IGNORECASE)
    if not label_match:
        return None
    rest = label_match.group(1).strip()
    # Clean it with _clean_name_line to strip trailing junk
    rest = _clean_name_line(rest)
    if rest and _is_likely_name(rest):
        return rest
    # Try just first 2-3 words after label
    words = rest.split()
    for n in [3, 2]:
        if len(words) >= n:
            candidate = ' '.join(words[:n])
            if _is_likely_name(candidate):
                return candidate
    return None


def _clean_name_line(line: str) -> str:
    """Clean a potential name line — remove titles, roles, special chars"""
    # Remove common prefixes
    line = re.sub(r'^(Mr\.|Mrs\.|Ms\.|Dr\.|Prof\.)\s*', '', line, flags=re.IGNORECASE)
    # Remove everything after a comma or pipe (role, title, location)
    line = re.split(r'[,|]', line)[0].strip()
    # Remove parenthetical content
    line = re.sub(r'\([^)]*\)', '', line).strip()
    # Remove trailing numbers, phone, email fragments
    line = re.sub(r'\s*\+?\d[\d\s\-]{6,}', '', line).strip()
    line = re.sub(r'\s*[\w.+-]+@[\w.-]+', '', line).strip()
    # Remove trailing "Email" or "email" or "Email:" left over
    line = re.sub(r'\s+[Ee]mail:?\s*$', '', line).strip()
    # Remove trailing role/section words that get stuck to names
    trailing_junk = [
        'virtualization', 'server', 'relevant', 'experience', 'email',
        'mobile', 'phone', 'tel', 'senior', 'junior', 'platforms',
    ]
    for word in trailing_junk:
        line = re.sub(r'\s+' + word + r'\b.*$', '', line, flags=re.IGNORECASE).strip()
    # Remove non-alpha chars except spaces and dots (for initials like "K.")
    line = re.sub(r'[^\w\s.]', ' ', line)
    line = re.sub(r'\s+', ' ', line).strip()
    return line


def _name_from_filename(file_name: str) -> Optional[str]:
    """Extract a name from the resume filename"""
    name = file_name
    # Remove common suffixes/prefixes
    remove_words = [
        'resume', 'cv', 'bio', 'biography', 'updated', 'final', 'new',
        'latest', 'dpn', 'advisory', 'internal', 'deloitte',
        'tosca', 'automation', 'dcipl', 'technology', 'consultant',
        'developer', 'engineer', 'manager', 'analyst', 'senior', 'junior',
        'profile', 'feb', 'jan', 'mar', 'apr', 'may', 'jun',
        'jul', 'aug', 'sep', 'oct', 'nov', 'dec',
    ]
    # Remove date patterns (2023, 2024, 2025, etc.)
    name = re.sub(r'\b20\d{2}\b', '', name)
    # Remove date patterns like "11Feb2025", "11Feb", "Feb2025"
    name = re.sub(r'\d{1,2}(?:Jan|Feb|Mar|Apr|May|Jun|Jul|Aug|Sep|Oct|Nov|Dec)\d{0,4}', '', name, flags=re.IGNORECASE)
    # Remove numbering like (1), _2, etc.
    name = re.sub(r'[\(\)]\s*\d+\s*[\(\)]?', '', name)
    name = re.sub(r'_\d+$', '', name)
    # Replace separators with spaces
    name = name.replace('_', ' ').replace('-', ' ')
    # Remove known non-name words
    for word in remove_words:
        name = re.sub(r'\b' + word + r'\b', '', name, flags=re.IGNORECASE)
    # Clean up
    name = re.sub(r'\s+', ' ', name).strip()
    # Remove trailing/leading numbers
    name = re.sub(r'^\d+\s*', '', name)
    name = re.sub(r'\s*\d+$', '', name)
    name = name.strip()

    if name and len(name) >= 3:
        # Title case if needed
        if name == name.upper() or name == name.lower():
            name = name.title()
        return name
    return None


def _extract_email(text: str) -> Optional[str]:
    """Extract email address via regex"""
    match = re.search(r'[\w.+-]+@[\w-]+\.[\w.-]+', text)
    return match.group(0) if match else None


def _extract_phone(text: str) -> Optional[str]:
    """Extract phone number via regex"""
    patterns = [
        r'\+?\d{1,3}[-.\s]?\(?\d{3}\)?[-.\s]?\d{3}[-.\s]?\d{4}',
        r'\+?\d{10,13}',
        r'\(\d{3}\)\s*\d{3}[-.\s]?\d{4}',
    ]
    for pattern in patterns:
        match = re.search(pattern, text)
        if match:
            return match.group(0)
    return None


def scan_resume_directory(directory: str, extensions: List[str] = None) -> List[str]:
    """Scan a directory for resume files"""
    if extensions is None:
        extensions = [".pdf", ".docx", ".doc", ".txt"]

    resume_files = []
    for root, dirs, files in os.walk(directory):
        for file in files:
            if Path(file).suffix.lower() in extensions:
                resume_files.append(os.path.join(root, file))

    logger.info(f"Found {len(resume_files)} resume files in {directory}")
    return sorted(resume_files)


def get_resume_files() -> List[str]:
    """
    Get resume file paths — from Azure Blob Storage or local directory.
    Automatically uses the configured source (USE_BLOB_STORAGE setting).
    """
    from config.settings import settings

    if settings.USE_BLOB_STORAGE:
        logger.info("Fetching resumes from Azure Blob Storage...")
        from parsers.blob_reader import get_blob_reader
        reader = get_blob_reader()
        return reader.download_new_and_modified()
    else:
        logger.info(f"Scanning local directory: {settings.RESUMES_DIR}")
        return scan_resume_directory(settings.RESUMES_DIR)


def get_resume_files_full_sync() -> List[str]:
    """
    Full sync — download ALL resumes from blob storage (first-time run).
    """
    from config.settings import settings

    if settings.USE_BLOB_STORAGE:
        logger.info("Full sync: downloading ALL resumes from Azure Blob Storage...")
        from parsers.blob_reader import get_blob_reader
        reader = get_blob_reader()
        return reader.download_all()
    else:
        return scan_resume_directory(settings.RESUMES_DIR)

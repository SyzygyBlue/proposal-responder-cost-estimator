import re
import os
import sys
from pathlib import Path
import json
import argparse
import hashlib
import PyPDF2
from collections import defaultdict
from datetime import datetime
import logging
import textwrap
import csv
try:
    from spellchecker import SpellChecker
except ImportError:
    SpellChecker = None

# Configure logging
logging.basicConfig(
    level=logging.INFO,
    format='%(asctime)s - %(levelname)s - %(message)s',
    handlers=[
        logging.StreamHandler(sys.stdout),
        logging.FileHandler('rfp_analysis.log')
    ]
)
logger = logging.getLogger(__name__)

class RFPAnalyzer:
    def __init__(self, pdf_path):
        self.pdf_path = Path(pdf_path)
        self.output_dir = self.pdf_path.parent / "rfp_analysis"
        self.output_dir.mkdir(exist_ok=True)
        self.sections = {}
        self.top_level_sections = []  # populated in run_analysis
        # Initialize spell checker lazily; building upfront for reuse (optional)
        self._spell = SpellChecker(distance=1) if SpellChecker is not None else None
        
    def extract_text_from_pdf(self):
        """Extract text directly from PDF and clean it up."""
        logger.info(f"Extracting text from {self.pdf_path}...")
        
        # Check if file exists and is accessible
        if not self.pdf_path.exists():
            logger.error(f"PDF file not found: {self.pdf_path}")
            raise FileNotFoundError(f"PDF file not found: {self.pdf_path}")
            
        if not os.access(self.pdf_path, os.R_OK):
            logger.error(f"No read permission for file: {self.pdf_path}")
            raise PermissionError(f"No read permission for file: {self.pdf_path}")
        
        text = ""
        
        try:
            with open(self.pdf_path, 'rb') as file:
                # Try to read the PDF
                try:
                    reader = PyPDF2.PdfReader(file)
                    num_pages = len(reader.pages)
                    
                    if num_pages == 0:
                        logger.error("The PDF contains no pages")
                        raise ValueError("The PDF contains no pages")
                    
                    logger.info(f"  - Found {num_pages} pages in the PDF")
                    
                    # Extract text from each page
                    for i, page in enumerate(reader.pages, 1):
                        try:
                            page_text = page.extract_text()
                            if page_text:
                                # Add page header for reference
                                text += f"\n--- Page {i} ---\n{page_text}"
                            logger.info(f"  - Processed page {i}/{num_pages}")
                        except Exception as e:
                            logger.warning(f"  - Warning: Could not extract text from page {i}: {str(e)}")
                            continue
                    
                    if not text.strip():
                        logger.error("No text could be extracted from the PDF. The document may be scanned or encrypted.")
                        raise ValueError("No text could be extracted from the PDF. The document may be scanned or encrypted.")
                        
                except PyPDF2.PdfReadError as e:
                    logger.error(f"Error reading PDF: {str(e)}. The file may be corrupted or encrypted.")
                    raise Exception(f"Error reading PDF: {str(e)}. The file may be corrupted or encrypted.")
            
            if not text.strip():
                raise ValueError("No text could be extracted from the PDF. The document may be scanned or encrypted.")
                
        except Exception as e:
            raise Exception(f"Error processing PDF: {str(e)}")
        
        return text
    
    def clean_text(self, text):
        """Clean and normalize the extracted text while preserving line breaks and potential headers."""
        lines = text.split('\n')
        cleaned_lines = []
        for raw in lines:
            line = raw.strip()
            if not line:
                cleaned_lines.append('')
                continue
            # Drop explicit page footer/header lines like "Page X of Y"
            if re.match(r'^\s*Page\s+\d+\s*(?:of\s*\d+)?\s*$', line, re.IGNORECASE):
                continue
            # Normalize internal whitespace but keep line boundaries
            line = re.sub(r'[ \t]+', ' ', line)
            # Skip lines that are just a bare number
            if re.match(r'^\d+$', line):
                continue
            cleaned_lines.append(line)
        # Rebuild text with single newlines; collapse 3+ newlines to 2
        cleaned_text = '\n'.join(cleaned_lines)
        cleaned_text = re.sub(r'\n{3,}', '\n\n', cleaned_text)
        return cleaned_text.strip()
    
    def _parse_pages(self, raw_text):
        """Parse the raw extracted text (with page markers) into a list of pages with lines.
        Returns a list of dicts: { 'page': int, 'lines': [str, ...] }
        """
        pages = []
        # We inserted markers like: "\n--- Page {i} ---\n"
        parts = re.split(r"\n--- Page\s+(\d+)\s+---\n", raw_text)
        # parts: ['', '1', 'content1', '2', 'content2', ...]
        for i in range(1, len(parts), 2):
            try:
                page_no = int(parts[i])
            except ValueError:
                continue
            content = parts[i+1] if i + 1 < len(parts) else ""
            lines = [ln.rstrip() for ln in content.splitlines()]
            pages.append({'page': page_no, 'lines': lines})
        return pages

    def _parse_toc(self, raw_text, max_pages_to_scan: int = 6):
        """Parse the Table of Contents to obtain start pages for sections and exhibits.
        Returns a list of dicts with keys: type, number, name, start_page.
        """
        pages = self._parse_pages(raw_text)
        # Match TOC lines even when dots are spaced or Unicode ellipsis is used, capturing trailing page number
        dot_leaders = r"(?:[\.\u2026]\s*){3,}"
        end_page = r"(\d+)\s*$"
        sec_toc = re.compile(rf"^\s*SECTION\s+(\d+(?:\.\d+)?)\s*(?:[–\-—]|:)\s*(.*?)\s*{dot_leaders}{end_page}", re.IGNORECASE)
        ex_toc = re.compile(rf"^\s*EXHIBIT\s+([A-Z])\s*(?:[–\-—]|:)\s*(.*?)\s*{dot_leaders}{end_page}", re.IGNORECASE)
        found = []
        for p in pages:
            if p['page'] > max_pages_to_scan:
                break
            for line in p['lines']:
                l = line.strip()
                if not l:
                    continue
                m1 = sec_toc.match(l)
                if m1:
                    found.append({
                        'type': 'section',
                        'number': m1.group(1).strip(),
                        'name': re.sub(r"\s+", " ", m1.group(2).strip().rstrip('.·•')),
                        'start_page': int(m1.group(3))
                    })
                    continue
                m2 = ex_toc.match(l)
                if m2:
                    found.append({
                        'type': 'exhibit',
                        'number': m2.group(1).strip(),
                        'name': re.sub(r"\s+", " ", m2.group(2).strip().rstrip('.·•')),
                        'start_page': int(m2.group(3))
                    })
        # Deduplicate by (type, number)
        seen = set()
        unique = []
        for h in sorted(found, key=lambda x: x['start_page']):
            key = (h['type'], h['number'].lower())
            if key in seen:
                continue
            seen.add(key)
            unique.append(h)
        return unique

    def _fix_spaced_caps(self, text: str) -> str:
        """Fix OCR spacing like 'P R O J E C T' or 'O VERVIEW' -> 'PROJECT', 'OVERVIEW'."""
        def fix_token(tok: str) -> str:
            if re.fullmatch(r'(?:[A-Z]\s?){3,}', tok):
                return tok.replace(' ', '')
            # Fix patterns like 'O VERVIEW' -> 'OVERVIEW'
            if re.match(r'^[A-Z]\s+[A-Z]{2,}', tok):
                return tok.replace(' ', '')
            return tok
        # Only apply to all-caps-ish words to avoid mangling sentences
        tokens = text.split(' ')
        tokens = [fix_token(t) for t in tokens]
        fixed = ' '.join(tokens)
        # Join split ALL-CAPS parts like 'EXCEPTI ONS' -> 'EXCEPTIONS' but avoid stopwords like 'OF', 'AND'
        stop_caps = {"OF", "AND", "OR", "THE", "IN", "TO", "FOR", "BY", "ON"}
        fixed = re.sub(r'\b([A-Z]{3,})\s+([A-Z]{2,4})\b',
                       lambda m: m.group(1) + (m.group(2) if m.group(2) not in stop_caps else ' ' + m.group(2)),
                       fixed)
        return fixed

    def _fix_common_ocr_artifacts(self, text: str) -> str:
        """Fix common OCR artifacts: hyphen spacing, spaced emails, space before punctuation."""
        s = text
        # Collapse space before punctuation
        s = re.sub(r'\s+([,.;:])', r'\1', s)
        # Normalize hyphenation spacing (e.g., 'non -responsive', 'E -Verify')
        s = re.sub(r'\b([A-Za-z])\s*-\s*([A-Za-z])\b', r'\1-\2', s)
        return s

    def _fix_emails(self, text: str) -> str:
        """Fix email addresses by removing stray spaces in local and domain parts.
        Example: 'procurement @cityofdoral. co m' -> 'procurement@cityofdoral.com'"""
        def repl(m):
            local = re.sub(r'\s+', '', m.group(1))
            domain = re.sub(r'\s+', '', m.group(2))
            # Collapse multiple dots
            domain = re.sub(r'\.{2,}', '.', domain)
            return f"{local}@{domain}"
        # Match local@domain allowing spaces throughout domain
        return re.sub(r'\b([A-Za-z0-9._%+-]+)\s*@\s*([A-Za-z0-9.\s-]+)\b', repl, text)

    def _spell_join_splits(self, text: str) -> str:
        """Join across-token splits if the concatenation is a known dictionary word.
        Only joins adjacent alphabetic tokens when the combined lower-case is known/corrected by SpellChecker."""
        if self._spell is None:
            return text
        tokens = text.split(' ')
        out = []
        i = 0
        while i < len(tokens):
            t1 = tokens[i]
            if i + 1 < len(tokens):
                t2 = tokens[i+1]
                if re.fullmatch(r"[A-Za-z]+", t1) and re.fullmatch(r"[A-Za-z]+", t2):
                    combined = (t1 + t2)
                    cl = combined.lower()
                    # If combined is known or the best correction is exactly the combined, accept
                    if self._spell.known([cl]) or self._spell.correction(cl) == cl:
                        # Preserve original case style based on t1/t2
                        if t1.isupper() and t2.isupper():
                            out.append(combined.upper())
                        elif t1[:1].isupper() and t1[1:].islower() and t2.islower():
                            out.append(combined[:1].upper() + combined[1:])
                        else:
                            out.append(combined)
                        i += 2
                        continue
            out.append(t1)
            i += 1
        return ' '.join(out)

    def _cleanup_text(self, text: str) -> str:
        """Apply standard cleanup chain to a text fragment used in blocks/requirements."""
        s = re.sub(r'\s+', ' ', text).strip()
        s = self._fix_spaced_caps(s)
        s = self._fix_common_ocr_artifacts(s)
        s = self._spell_join_splits(s)
        s = re.sub(r'\s+', ' ', s).strip()
        return s

    # ---------- Enrichment helpers: categorization, technologies, LOE ----------
    def _categorize_and_tag(self, text: str):
        t = text.lower()
        cats = []
        tags = []
        def add(cat, *tg):
            if cat not in cats:
                cats.append(cat)
            for x in tg:
                if x not in tags:
                    tags.append(x)
        # Heuristic categories
        if any(k in t for k in ['nlp', 'natural language', 'intent', 'entity', 'sentiment']):
            add('nlp', 'language-understanding')
        if any(k in t for k in ['bilingual', 'multilingual', 'spanish', 'translation']):
            add('localization', 'i18n')
        if any(k in t for k in ['scrape', 'scraping', 'crawler', 'crawl']):
            add('data_integration', 'web-scraping')
        if any(k in t for k in ['crm', 'salesforce', 'dynamics']):
            add('integration', 'crm')
        if any(k in t for k in ['ivr', 'voice']):
            add('channels', 'ivr')
        if any(k in t for k in ['whatsapp', 'facebook', 'instagram', 'social media']):
            add('channels', 'social')
        if any(k in t for k in ['encrypt', 'pii', 'privacy', 'security', 'compliance']):
            add('security', 'privacy')
        if 'wcag' in t or 'accessibility' in t:
            add('accessibility', 'wcag-2.1')
        if any(k in t for k in ['power bi', 'dashboard', 'analytics', 'kpi']):
            add('analytics', 'reporting')
        if any(k in t for k in ['sms', 'text messaging']):
            add('notifications', 'sms')
        if any(k in t for k in ['pdf', 'docx', 'sharepoint', 'document']):
            add('document_parsing', 'file-ingestion')
        if any(k in t for k in ['multiple urls', 'multi-url', 'urls', 'domains']):
            add('infrastructure', 'routing')
        if any(k in t for k in ['workflow', 'orchestr']):
            add('workflow', 'orchestration')
        if any(k in t for k in ['training', 'support']):
            add('enablement', 'training-support')
        if not cats:
            add('general')
        return cats[0], tags

    def _suggest_technologies(self, text: str, tags: list):
        t = text.lower()
        techs = []
        def add(x):
            if x not in techs:
                techs.append(x)
        # NLP
        if any(k in t for k in ['nlp', 'natural language', 'intent', 'entity', 'llm', 'sentiment']):
            add('LLM (OpenAI/Azure OpenAI)')
            add('NLP pipeline (spaCy/Text Analytics)')
            if 'sentiment' in t:
                add('Sentiment analysis (Azure Cognitive Services)')
        # Localization
        if any(k in t for k in ['bilingual', 'multilingual', 'spanish', 'translation']):
            add('Language detection')
            add('Translation API (Azure Translator)')
        # Scraping
        if any(k in t for k in ['scrape', 'scraping', 'crawler', 'crawl']):
            add('HTTP crawler (Requests + BeautifulSoup)')
            add('Headless browser (Playwright/Selenium)')
            add('Scheduler (cron/Azure Functions Timer)')
        # CRM
        if 'crm' in t or 'salesforce' in t or 'dynamics' in t:
            add('CRM connector (Salesforce/Microsoft Dynamics)')
        # IVR / Social
        if 'ivr' in t or 'voice' in t:
            add('Twilio Voice / IVR')
        if any(k in t for k in ['whatsapp', 'facebook', 'instagram']):
            add('Social APIs (Meta WhatsApp/Facebook/Instagram)')
        # Security & Privacy
        if any(k in t for k in ['encrypt', 'pii', 'privacy', 'security', 'compliance']):
            add('Encryption at rest (AES-256) & in transit (TLS 1.2+)')
            add('Key management (Azure Key Vault)')
            add('Audit logging')
        # Accessibility
        if 'wcag' in t or 'accessibility' in t:
            add('WCAG 2.1 AA conformance')
        # Analytics / BI
        if 'power bi' in t or 'dashboard' in t or 'analytics' in t or 'kpi' in t:
            add('Power BI integration')
            add('Telemetry (Azure Application Insights)')
        # SMS
        if 'sms' in t or 'text messaging' in t:
            add('Twilio SMS')
        # Document parsing
        if any(k in t for k in ['pdf', 'docx', 'sharepoint', 'document']):
            add('PDF parsing (PyPDF2)')
            add('SharePoint API')
            add('Document AI (Azure Form Recognizer)')
        # Infra hints
        if any(k in t for k in ['multiple urls', 'multi-url', 'urls', 'domains']):
            add('Reverse proxy / Multi-hostname config')
        return techs

    def _estimate_loe(self, text: str, category: str, tags: list, techs: list):
        t = text.lower()
        base_days = 3
        cat_days = {
            'nlp': 6,
            'localization': 5,
            'data_integration': 8,
            'integration': 12,
            'channels': 10,
            'security': 6,
            'accessibility': 4,
            'analytics': 6,
            'notifications': 4,
            'document_parsing': 8,
            'workflow': 5,
            'infrastructure': 6,
            'enablement': 3,
            'general': 3,
        }
        days = cat_days.get(category, base_days)
        # Modifiers
        if 'must' in t:
            days += 1
        if 'should' in t:
            days -= 1
        if 'daily' in t or 'across multiple' in t or 'multiple urls' in t:
            days += 2
        if 'integrat' in t and any(k in t for k in ['salesforce', 'dynamics', 'ivr', 'whatsapp', 'facebook', 'instagram']):
            days += 4
        days = max(1, days)
        size = 'S' if days <= 3 else 'M' if days <= 8 else 'L' if days <= 15 else 'XL'
        confidence = 0.6
        if 'optional' in t:
            confidence -= 0.1
        return {
            'size': size,
            'effort_person_days': days,
            'confidence': round(confidence, 2)
        }

    def _priority_for_requirement(self, text: str, category: str) -> str:
        """Assign a basic roadmap priority."""
        t = text.lower()
        if any(k in t for k in ['must', 'shall', 'required', 'shall not', 'must not']):
            return 'must-have'
        if category in ('security', 'accessibility'):
            return 'must-have'
        if 'should' in t or 'recommended' in t:
            return 'should-have'
        if 'optional' in t or 'may' in t or 'could' in t:
            return 'nice-to-have'
        return 'should-have'

    def _staffing_mix_for(self, category: str, loe_days: int):
        """Return recommended staffing mix per category as list of {role, percent, effort_days}."""
        # Percentages should roughly sum to 100
        mixes = {
            'nlp': [('NLP Engineer', 50), ('Backend Engineer', 20), ('QA Engineer', 20), ('Project Manager', 10)],
            'localization': [('Frontend/UX', 35), ('NLP Engineer', 20), ('QA Engineer', 30), ('Project Manager', 15)],
            'data_integration': [('Data Engineer', 40), ('Backend Engineer', 25), ('DevOps/SRE', 20), ('QA Engineer', 10), ('Project Manager', 5)],
            'integration': [('Integrations Engineer', 45), ('Backend Engineer', 30), ('QA Engineer', 15), ('Project Manager', 10)],
            'channels': [('Integrations Engineer', 40), ('Backend Engineer', 30), ('QA Engineer', 20), ('Project Manager', 10)],
            'security': [('Backend Engineer', 40), ('DevOps/SRE', 30), ('QA Engineer', 20), ('Project Manager', 10)],
            'accessibility': [('Frontend/UX', 50), ('QA Engineer', 35), ('Project Manager', 15)],
            'analytics': [('Data Engineer', 40), ('Backend Engineer', 30), ('QA Engineer', 20), ('Project Manager', 10)],
            'notifications': [('Integrations Engineer', 40), ('Backend Engineer', 30), ('QA Engineer', 20), ('Project Manager', 10)],
            'document_parsing': [('Data Engineer', 40), ('Backend Engineer', 30), ('QA Engineer', 20), ('Project Manager', 10)],
            'workflow': [('Backend Engineer', 40), ('Frontend/UX', 30), ('QA Engineer', 20), ('Project Manager', 10)],
            'infrastructure': [('DevOps/SRE', 50), ('Backend Engineer', 25), ('QA Engineer', 15), ('Project Manager', 10)],
            'enablement': [('Project Manager', 40), ('Business Analyst', 40), ('QA Engineer', 20)],
            'general': [('Project Manager', 40), ('Business Analyst', 30), ('QA Engineer', 30)]
        }
        chosen = mixes.get(category, mixes['general'])
        staffing = []
        remaining = loe_days
        for i, (role, pct) in enumerate(chosen):
            # Allocate by percentage, last role gets remainder to ensure sum
            if i < len(chosen) - 1:
                days = max(0, round(loe_days * pct / 100))
                remaining -= days
            else:
                days = max(0, remaining)
            staffing.append({'role': role, 'percent': pct, 'effort_person_days': days})
        return staffing

    def _compute_dependencies(self, requirements_index: list):
        """Infer simple dependencies between requirements using heuristics.
        Returns mapping id -> [ids]."""
        # Build quick lookups
        by_id = {r['id']: r for r in requirements_index}
        ids = [r['id'] for r in requirements_index]
        deps = {r['id']: [] for r in requirements_index}
        # Helper checkers
        def text_of(r):
            return (r.get('text') or '').lower()
        def has_tech(r, keyword):
            techs = r.get('analysis', {}).get('technologies', []) or []
            return any(keyword.lower() in t.lower() for t in techs)
        # Precompute candidates
        telemetry_like = [r for r in requirements_index if (
            'performance data' in text_of(r) or 'logging' in text_of(r) or 'audit' in text_of(r) or has_tech(r, 'Telemetry')
        )]
        integration_reqs = [r for r in requirements_index if r.get('analysis', {}).get('category') == 'integration']
        security_reqs = [r for r in requirements_index if r.get('analysis', {}).get('category') == 'security']
        for r in requirements_index:
            t = text_of(r)
            cat = r.get('analysis', {}).get('category')
            # Analytics / dashboards depend on telemetry/perf data
            if cat == 'analytics' or 'power bi' in t or 'dashboard' in t:
                for cand in telemetry_like:
                    if cand['id'] != r['id'] and cand['id'] not in deps[r['id']]:
                        deps[r['id']].append(cand['id'])
                deps[r['id']] = deps[r['id']][:3]
            # Channels IVR/social may depend on integrations
            if cat == 'channels' or 'ivr' in t or 'whatsapp' in t or 'facebook' in t or 'instagram' in t:
                for cand in integration_reqs:
                    if cand['id'] != r['id'] and cand['id'] not in deps[r['id']]:
                        deps[r['id']].append(cand['id'])
                deps[r['id']] = deps[r['id']][:3]
            # Integration involving PII/consent depends on security
            if cat == 'integration' and ('pii' in t or 'consent' in t or 'privacy' in t or 'encrypt' in t):
                for cand in security_reqs:
                    if cand['id'] != r['id'] and cand['id'] not in deps[r['id']]:
                        deps[r['id']].append(cand['id'])
                deps[r['id']] = deps[r['id']][:3]
        return deps

    def _normalize_json_content(self, lines):
        """Normalize lines for JSON content: strip page headers, fix OCR spacing, join."""
        normalized = []
        drop_patterns = [
            re.compile(r'^\s*ITN\s+No\.?\s*\d{4}\s*-\s*\d+\s+Page\s+\d+\s*$', re.IGNORECASE),
            re.compile(r'^\s*Page\s+\d+\s*(?:of\s*\d+)?\s*$', re.IGNORECASE)
        ]
        for ln in lines:
            s = ln.strip()
            if not s:
                normalized.append('')
                continue
            if any(pat.match(s) for pat in drop_patterns):
                continue
            s = re.sub(r'\s+', ' ', s)
            s = self._fix_spaced_caps(s)
            s = self._fix_common_ocr_artifacts(s)
            s = self._fix_emails(s)
            s = self._spell_join_splits(s)
            normalized.append(s)
        # Collapse multiple blank lines
        txt = '\n'.join(normalized)
        txt = re.sub(r'\n{3,}', '\n\n', txt)
        return txt.strip()

    def _split_requirement_sentences(self, text: str):
        """Split a long requirement text into smaller requirement-like sentences.
        Keeps only fragments containing mandate verbs."""
        must_words = re.compile(r'\b(must|shall|should|will|required|require|needs? to|shall not|must not)\b', re.IGNORECASE)
        # Split on sentence boundaries while preserving numbers like 2.10 as boundaries
        # First, split on section numbering tokens to avoid gluing them together
        parts = re.split(r'(?=\b\d+\.\d+\b)', text)
        sentences = []
        for part in parts:
            frags = re.split(r'(?<=[\.;:])\s+', part)
            for f in frags:
                frag = f.strip()
                if len(frag) < 5:
                    continue
                if must_words.search(frag):
                    sentences.append(frag)
        # Fallback: if nothing matched, return original text
        return sentences or [text]

    def _extract_requirements_from_text(self, text: str):
        """Extract requirement statements (bullets/numbered) likely to be compliance items."""
        lines = text.splitlines()
        bullet_start = re.compile(r'^(?:[-*•]\s+|\d+[\.)]\s+|[A-Za-z][\.)]\s+)')
        items = []
        current = []
        for ln in lines:
            s = ln.strip()
            if not s:
                if current:
                    items.append(' '.join(current))
                    current = []
                continue
            if bullet_start.match(s):
                if current:
                    items.append(' '.join(current))
                current = [re.sub(r'^(?:[-*•]\s+|\d+[\.)]\s+|[A-Za-z][\.)]\s+)', '', s).strip()]
            else:
                if current:
                    current.append(s)
        if current:
            items.append(' '.join(current))
        # Filter for compliance verbs and vendor-facing subjects
        must_words = re.compile(r'\b(must|shall|should|will|required|require|needs? to|shall not|must not)\b', re.IGNORECASE)
        subject_words = re.compile(r'\b(proposer|proposers|respondent|respondents|bidder|bidders|vendor|vendors|contractor|contractors|solution|solutions|system|systems|chatbot|chatbots|provider|providers|offeror|offerors|proponent|proponents)\b', re.IGNORECASE)
        cleaned = []
        for it in items:
            it = re.sub(r'\s+', ' ', it).strip()
            if len(it) < 5:
                continue
            if must_words.search(it) and subject_words.search(it):
                cleaned.append(it)
        # De-duplicate
        seen = set()
        uniq = []
        for it in cleaned:
            if it.lower() in seen:
                continue
            seen.add(it.lower())
            uniq.append(it)
        return uniq

    def _segment_blocks_with_pages(self, lines_by_page):
        """Segment text into blocks (bullets and paragraphs) preserving start page.
        Returns list of dicts: { 'text': str, 'page': int, 'type': 'bullet'|'paragraph' }
        """
        bullet_start = re.compile(r'^(?:[-*•]\s+|\d+[\.)]\s+|[A-Za-z][\.)]\s+)')
        blocks = []
        cur_lines = []
        cur_page = None
        cur_type = None
        def flush():
            nonlocal cur_lines, cur_page, cur_type
            if cur_lines:
                text = self._cleanup_text(' '.join(cur_lines))
                if text:
                    blocks.append({'text': text, 'page': cur_page, 'type': cur_type or 'paragraph'})
            cur_lines = []
            cur_page = None
            cur_type = None
        for pg, ln in lines_by_page:
            s = ln.rstrip()
            if not s.strip():
                flush()
                continue
            is_bullet = bool(bullet_start.match(s.strip()))
            if is_bullet:
                cleaned = re.sub(r'^(?:[-*•]\s+|\d+[\.)]\s+|[A-Za-z][\.)]\s+)', '', s.strip())
                if cur_type == 'bullet' and cur_lines:
                    # Finish previous bullet and start a new one
                    flush()
                elif cur_type == 'paragraph' and cur_lines:
                    # Finish paragraph block before starting a bullet
                    flush()
                # start new bullet block
                cur_type = 'bullet'
                if cur_page is None:
                    cur_page = pg
                else:
                    # For a new bullet, reset start page to this line
                    cur_page = pg
                cur_lines = [cleaned]
            else:
                if cur_type == 'bullet' and cur_lines:
                    # Treat as continuation of current bullet until blank line or next bullet
                    cur_lines.append(s.strip())
                else:
                    if cur_type != 'paragraph' and cur_lines:
                        flush()
                    if cur_type != 'paragraph':
                        cur_type = 'paragraph'
                        cur_page = pg
                        cur_lines = [s.strip()]
                    else:
                        cur_lines.append(s.strip())
        flush()
        return blocks

    def _extract_requirements_with_pages(self, lines_by_page):
        """Extract requirement items preserving the first page on which the bullet starts.
        lines_by_page: iterable of tuples (page_number:int, line_text:str)
        Returns list of dicts: { 'text': str, 'page': int }
        """
        bullet_start = re.compile(r'^(?:[-*•]\s+|\d+[\.)]\s+|[A-Za-z][\.)]\s+)')
        items = []
        current_lines = []
        current_page = None
        for pg, ln in lines_by_page:
            s = ln.strip()
            if not s:
                if current_lines:
                    items.append({'text': ' '.join(current_lines), 'page': current_page})
                    current_lines = []
                    current_page = None
                continue
            if bullet_start.match(s):
                if current_lines:
                    items.append({'text': ' '.join(current_lines), 'page': current_page})
                cleaned = re.sub(r'^(?:[-*•]\s+|\d+[\.)]\s+|[A-Za-z][\.)]\s+)', '', s).strip()
                current_lines = [cleaned]
                current_page = pg
            else:
                if current_lines:
                    current_lines.append(s)
        if current_lines:
            items.append({'text': ' '.join(current_lines), 'page': current_page})

        # Filter for compliance verbs and vendor-facing subjects (singular and plural)
        must_words = re.compile(r'\b(must|shall|should|will|required|require|needs? to|shall not|must not)\b', re.IGNORECASE)
        subject_words = re.compile(r'\b(proposer|proposers|respondent|respondents|bidder|bidders|vendor|vendors|contractor|contractors|solution|solutions|system|systems|chatbot|chatbots|provider|providers|offeror|offerors|proponent|proponents)\b', re.IGNORECASE)
        cleaned = []
        for it in items:
            txt = self._cleanup_text(it['text'])
            if len(txt) < 5:
                continue
            if must_words.search(txt) and subject_words.search(txt):
                cleaned.append({'text': txt, 'page': it['page']})

        # De-duplicate by text
        seen = set()
        uniq = []
        for it in cleaned:
            low = it['text'].lower()
            if low in seen:
                continue
            seen.add(low)
            uniq.append(it)
        return uniq

    def _refine_exhibit_start_pages(self, pages, headers):
        """Refine exhibits' start pages by scanning body for actual exhibit headers.
        Mutates headers in place.
        """
        page_map = {p['page']: p['lines'] for p in pages}
        # Build searchable text per page
        # Match exhibit mentions anywhere in the line so it catches '4.2 Exhibit "A" - ...'
        ex_header = re.compile(r'\bEXHIBIT\s+"?([A-Z])"?(?:\s*[–\-—:]\s*(.+))?\b', re.IGNORECASE)
        # Determine Section 4.0 page span, if present
        sec4 = None
        for h in headers:
            if h['type'] == 'section' and h['number'].startswith('4'):
                sec4 = h
                break
        for h in headers:
            if h['type'] != 'exhibit':
                continue
            current_best = h['start_page']
            found_page = None
            # Prefer to search within Section 4.0 span if available; else search from current_best onwards
            search_pages = []
            if sec4:
                # end_page may not yet be computed; default to last document page
                doc_last = max(page_map.keys()) if page_map else sec4['start_page']
                end_limit = sec4.get('end_page', doc_last)
                for pg in range(sec4['start_page'], max(end_limit, sec4['start_page']) + 1):
                    if pg in page_map:
                        search_pages.append(pg)
            else:
                search_pages = sorted([pg for pg in page_map.keys() if pg >= current_best])
            for pg in search_pages:
                if pg < current_best:
                    continue
                for ln in page_map[pg]:
                    m = ex_header.match(ln.strip())
                    if m and m.group(1).upper() == h['number'].upper():
                        found_page = pg
                        break
                if found_page is not None:
                    break
            if found_page is not None and found_page >= current_best:
                h['start_page'] = found_page
        return headers

    def identify_top_level_sections(self, raw_text):
        """Identify top-level sections based on TOC-style headers (SECTION X.0, EXHIBIT A, etc.)
        and return a list of sections with metadata including start page and line index.
        """
        pages = self._parse_pages(raw_text)
        # Try TOC-driven detection first for accurate start pages
        toc_headers = self._parse_toc(raw_text)
        if toc_headers:
            headers = []
            for h in toc_headers:
                title = f"SECTION {h['number']} – {h['name']}" if h['type'] == 'section' else f"EXHIBIT {h['number']} – {h['name']}"
                headers.append({
                    'type': h['type'],
                    'number': h['number'],
                    'name': h['name'],
                    'title': title,
                    'start_page': h['start_page'],
                    'start_line': 0
                })
            headers.sort(key=lambda h: (h['start_page'], h['start_line']))
            # refine exhibit start pages by scanning body headers
            headers = self._refine_exhibit_start_pages(pages, headers)
            sections = []
            for i, h in enumerate(headers):
                if i == len(headers) - 1:
                    end_page = pages[-1]['page']
                else:
                    nxt = headers[i+1]
                    end_page = h['start_page'] if nxt['start_page'] == h['start_page'] else (nxt['start_page'] - 1)
                sections.append({**h, 'end_page': end_page})
            return {'pages': pages, 'sections': sections}
        # Single-line variants like: SECTION 2.0 – SPECIAL TERMS AND CONDITIONS
        sec_pat = re.compile(r"^\s*SECTION\s+(\d+(?:\.\d+)?)\s*[–\-—]\s*(.+)$", re.IGNORECASE)
        ex_pat = re.compile(r"^\s*EXHIBIT\s+([A-Z])\s*[–\-—]\s*(.+)$", re.IGNORECASE)
        # Two-line variants like: 'SECTION 2.0' on one line, name on next line
        sec_pat_two = re.compile(r"^\s*SECTION\s+(\d+(?:\.\d+)?)\s*$", re.IGNORECASE)
        ex_pat_two = re.compile(r"^\s*EXHIBIT\s+([A-Z])\s*$", re.IGNORECASE)
        # Body headers sometimes appear as '2.0 SPECIAL TERMS AND CONDITIONS' (w/ optional dash)
        major_pat = re.compile(r"^\s*(\d+\.0)\s*(?:[–\-—]|:)\s*(.+)$", re.IGNORECASE)
        major_pat_nodash = re.compile(r"^\s*(\d+\.0)\s+([A-Z][A-Z \-/&]+)$")
        major_two = re.compile(r"^\s*(\d+\.0)\s*$")
        toc_noise = re.compile(r"\.{3,}\s*\d+\s*$")

        headers = []
        seen = set()  # to ensure uniqueness per (type, number)
        for p in pages:
            for idx, line in enumerate(p['lines']):
                l = line.strip()
                if not l:
                    continue
                m1 = sec_pat.match(l)
                if m1:
                    # Skip TOC dotted-leader entries like "... 6"
                    if toc_noise.search(l):
                        continue
                    key = ( 'section', m1.group(1).strip().lower() )
                    if key in seen:
                        continue
                    headers.append({
                        'type': 'section',
                        'number': m1.group(1).strip(),
                        'name': m1.group(2).strip(),
                        'title': l,
                        'start_page': p['page'],
                        'start_line': idx
                    })
                    seen.add(key)
                    continue
                # Body major section: e.g., '2.0 SPECIAL TERMS AND CONDITIONS'
                m3 = major_pat.match(l)
                if m3 and not toc_noise.search(l):
                    key = ( 'section', m3.group(1).strip().lower() )
                    if key not in seen:
                        headers.append({
                            'type': 'section',
                            'number': m3.group(1).strip(),
                            'name': re.sub(r"\s+", " ", m3.group(2).strip()),
                            'title': f"SECTION {m3.group(1).strip()} – {re.sub(r'\s+', ' ', m3.group(2).strip())}",
                            'start_page': p['page'],
                            'start_line': idx
                        })
                        seen.add(key)
                        continue
                m3b = major_pat_nodash.match(l)
                if m3b and not toc_noise.search(l):
                    key = ( 'section', m3b.group(1).strip().lower() )
                    if key not in seen:
                        headers.append({
                            'type': 'section',
                            'number': m3b.group(1).strip(),
                            'name': re.sub(r"\s+", " ", m3b.group(2).strip()),
                            'title': f"SECTION {m3b.group(1).strip()} – {re.sub(r'\s+', ' ', m3b.group(2).strip())}",
                            'start_page': p['page'],
                            'start_line': idx
                        })
                        seen.add(key)
                        continue
                # Two-line major section: '2.0' on one line, then title next
                m3c = major_two.match(l)
                if m3c:
                    name = None
                    for j in range(idx+1, min(idx+6, len(p['lines']))):
                        nxt = p['lines'][j].strip()
                        if not nxt or toc_noise.search(nxt):
                            continue
                        name = re.sub(r"\s+", " ", nxt).strip()
                        break
                    if name:
                        key = ( 'section', m3c.group(1).strip().lower() )
                        if key not in seen:
                            headers.append({
                                'type': 'section',
                                'number': m3c.group(1).strip(),
                                'name': name,
                                'title': f"SECTION {m3c.group(1).strip()} – {name}",
                                'start_page': p['page'],
                                'start_line': idx
                            })
                            seen.add(key)
                # Two-line SECTION
                m1b = sec_pat_two.match(l)
                if m1b:
                    # Look ahead on same page for the next non-empty line as the name
                    name = None
                    for j in range(idx+1, min(idx+6, len(p['lines']))): # look ahead up to 5 lines
                        nxt = p['lines'][j].strip()
                        if not nxt:
                            continue
                        # Skip dotted TOC noise
                        if toc_noise.search(nxt):
                            continue
                        name = nxt
                        name = re.sub(r"\s+", " ", name).strip()
                        break
                    if name:
                        key = ( 'section', m1b.group(1).strip().lower() )
                        if key not in seen:
                            headers.append({
                                'type': 'section',
                                'number': m1b.group(1).strip(),
                                'name': name,
                                'title': f"SECTION {m1b.group(1).strip()} – {name}",
                                'start_page': p['page'],
                                'start_line': idx
                            })
                            seen.add(key)
                            continue
                # Single-line EXHIBIT/SECTION patterns first
                m2 = ex_pat.match(l)
                if m2:
                    # Skip TOC dotted-leader entries
                    if toc_noise.search(l):
                        continue
                    key = ( 'exhibit', m2.group(1).strip().lower() )
                    if key in seen:
                        continue
                    headers.append({
                        'type': 'exhibit',
                        'number': m2.group(1).strip(),
                        'name': m2.group(2).strip(),
                        'title': l,
                        'start_page': p['page'],
                        'start_line': idx
                    })
                    seen.add(key)
                    continue
                # Two-line EXHIBIT
                m2b = ex_pat_two.match(l)
                if m2b:
                    name = None
                    for j in range(idx+1, min(idx+6, len(p['lines']))):
                        nxt = p['lines'][j].strip()
                        if not nxt:
                            continue
                        if toc_noise.search(nxt):
                            continue
                        name = nxt
                        name = re.sub(r"\s+", " ", name).strip()
                        break
                    if name:
                        key = ( 'exhibit', m2b.group(1).strip().lower() )
                        if key not in seen:
                            headers.append({
                                'type': 'exhibit',
                                'number': m2b.group(1).strip(),
                                'name': name,
                                'title': f"EXHIBIT {m2b.group(1).strip()} – {name}",
                                'start_page': p['page'],
                                'start_line': idx
                            })
                            seen.add(key)

        # Sort headers by start_page then start_line
        headers.sort(key=lambda h: (h['start_page'], h['start_line']))

        # Build section spans with end_page boundaries
        sections = []
        for i, h in enumerate(headers):
            if i == len(headers) - 1:
                end_page = pages[-1]['page']
            else:
                nxt = headers[i+1]
                # If the next header is on the same page, keep end_page at current start_page
                end_page = h['start_page'] if nxt['start_page'] == h['start_page'] else (nxt['start_page'] - 1)
            sections.append({
                **h,
                'end_page': end_page
            })
        return {'pages': pages, 'sections': sections}

    def save_top_level_sections_json(self, top_level_info):
        """Save each top-level section as a JSON file with metadata and content.
        Returns list of file paths written.
        """
        pages = top_level_info['pages']
        sections = top_level_info['sections']
        # Map page number to lines for quick access
        page_map = {p['page']: p['lines'] for p in pages}
        out_dir = self.output_dir / 'sections_json'
        out_dir.mkdir(exist_ok=True)

        def safe_filename(s):
            s = s.lower()
            s = re.sub(r'[^a-z0-9\s_\-\./]', '', s)
            s = re.sub(r'[\s/]+', '_', s)
            s = re.sub(r'_+', '_', s)
            s = re.sub(r'[_\.]+$', '', s)
            return s

        written = []
        validation_entries = []
        requirements_index = []
        tech_counter = defaultdict(int)
        tech_refs = defaultdict(list)
        category_counter = defaultdict(int)
        suspect_rows = []  # collect suspect bullet candidates across sections
        mandate_re = re.compile(r'\b(must|shall|should|will|required|require|needs? to|shall not|must not)\b', re.IGNORECASE)
        for s in sections:
            start = s['start_page']
            end = s['end_page']
            # Compose content from page ranges
            lines = []
            lines_by_page = []
            for pg in range(start, end + 1):
                if pg in page_map:
                    # If this is the start page, include from start_line; else whole page
                    if pg == s['start_page']:
                        slice_from = s['start_line']
                        slice_lines = page_map[pg][slice_from:]
                        lines.extend(slice_lines)
                        lines_by_page.extend([(pg, L) for L in slice_lines])
                    else:
                        lines.extend(page_map[pg])
                        lines_by_page.extend([(pg, L) for L in page_map[pg]])
            content_text = self._normalize_json_content([ln for ln in lines if ln is not None])
            # Description: first ~60 words after the title line
            words = re.split(r'\s+', content_text)
            description = ' '.join(words[0:120]).strip()

            # Segment into blocks and extract requirements with pages
            blocks = self._segment_blocks_with_pages(lines_by_page)
            req_items = self._extract_requirements_with_pages(lines_by_page)
            # SOW heuristic: promote bullets in Scope/Technical sections when they contain mandate verbs
            is_sow = (s['type'] == 'section' and (
                'scope of work' in s['name'].lower() or 'technical' in s['name'].lower()
            ))
            existing_texts = set([it['text'].lower() for it in req_items])
            if is_sow:
                for b in blocks:
                    if b['type'] == 'bullet' and mandate_re.search(b['text']) and b['text'].lower() not in existing_texts:
                        req_items.append({'text': b['text'], 'page': b['page']})
                        existing_texts.add(b['text'].lower())
            # Capture coverage set of full original texts before splitting
            coverage_full_set = set([it['text'].lower() for it in req_items])
            # Split long requirement texts into sentence-like subrequirements
            expanded = []
            for it in req_items:
                for frag in self._split_requirement_sentences(it['text']):
                    expanded.append({'text': frag, 'page': it['page']})
            # Deduplicate after splitting
            dedup = []
            seen_split = set()
            for it in expanded:
                low = it['text'].lower()
                if low in seen_split:
                    continue
                seen_split.add(low)
                dedup.append(it)
            req_items = dedup
            # Add IDs and section numbers to each requirement
            def make_req_id(section_number: str, idx: int, text: str) -> str:
                base = f"{section_number.replace('.', '')}-{idx:03d}"
                h = hashlib.md5(text.encode('utf-8')).hexdigest()[:8]
                return f"REQ-{base}-{h}"
            requirements = []
            req_text_set = set([it['text'].lower() for it in req_items])
            for i, it in enumerate(req_items, 1):
                req_obj = {
                    'id': make_req_id(s['number'], i, it['text']),
                    'section_number': s['number'],
                    'section_title': s['title'],
                    'page': it['page'],
                    'text': it['text']
                }
                requirements.append(req_obj)
                # Enrich with categorization, technologies, and LOE
                cat, tags = self._categorize_and_tag(req_obj['text'])
                techs = self._suggest_technologies(req_obj['text'], tags)
                loe = self._estimate_loe(req_obj['text'], cat, tags, techs)
                priority = self._priority_for_requirement(req_obj['text'], cat)
                staffing = self._staffing_mix_for(cat, loe['effort_person_days'])
                for tname in techs:
                    tech_counter[tname] += 1
                    tech_refs[tname].append(req_obj['id'])
                category_counter[cat] += 1
                requirements_index.append({
                    'id': req_obj['id'],
                    'section_number': req_obj['section_number'],
                    'section_title': s['title'],
                    'page': req_obj['page'],
                    'text': req_obj['text'],
                    'analysis': {
                        'category': cat,
                        'tags': tags,
                        'technologies': techs,
                        'loe': loe,
                        'priority': priority,
                        'staffing': staffing,
                        'dependencies': [],
                        'risk_notes': None,
                        'status': 'pending'
                    }
                })

            # Build non-requirements by subtracting requirement texts from blocks
            def make_nonreq_id(section_number: str, idx: int, text: str) -> str:
                base = f"{section_number.replace('.', '')}-{idx:03d}"
                h = hashlib.md5(text.encode('utf-8')).hexdigest()[:8]
                return f"NREQ-{base}-{h}"
            non_requirements = []
            n_idx = 1
            seen_nreq = set()
            for b in blocks:
                low = b['text'].lower()
                if low in req_text_set or low in coverage_full_set:
                    continue
                if low in seen_nreq:
                    continue
                # If it's a bullet with a mandate verb, do not include as non-requirement; log to suspects instead
                if b['type'] == 'bullet' and mandate_re.search(b['text']):
                    suspect_rows.append([s['number'], s['title'], b['page'], b['type'], b['text']])
                    continue
                seen_nreq.add(low)
                non_requirements.append({
                    'id': make_nonreq_id(s['number'], n_idx, b['text']),
                    'section_number': s['number'],
                    'section_title': s['title'],
                    'page': b['page'],
                    'text': b['text'],
                    'block_type': b['type']
                })
                n_idx += 1

            meta = {
                'source_file': str(self.pdf_path.name),
                'section_type': s['type'],
                'section_number': s['number'],
                'section_name': s['name'],
                'section_title': s['title'],
                'start_page': s['start_page'],
                'end_page': s['end_page'],
                'created_at': datetime.now().isoformat(timespec='seconds'),
                'content': content_text,
                'description': description,
                'requirements': requirements,
                'non_requirements': non_requirements
            }

            # Build filename like: section_1_0_general_terms_and_conditions.json or exhibit_a_required_submission_forms.json
            prefix = f"section_{s['number'].replace('.', '_')}" if s['type'] == 'section' else f"exhibit_{s['number'].lower()}"
            fname = safe_filename(f"{prefix}_{s['name']}.json")
            out_path = out_dir / fname

            with open(out_path, 'w', encoding='utf-8') as f:
                json.dump(meta, f, ensure_ascii=False, indent=2)
            written.append(out_path)

            # Add to validation entries
            validation_entries.append({
                'file': str(out_path),
                'section_title': s['title'],
                'section_number': s['number'],
                'start_page': s['start_page'],
                'end_page': s['end_page'],
                'requirements_count': len(requirements),
                'non_requirements_count': len(non_requirements),
                'total_blocks': len(blocks)
            })

        # Initial validation log (will be overwritten after exhibit derivation)
        val_dir = self.output_dir / 'analysis_output'
        val_dir.mkdir(exist_ok=True)
        val_path = val_dir / 'validation_log.json'
        with open(val_path, 'w', encoding='utf-8') as vf:
            json.dump({
                'created_at': datetime.now().isoformat(timespec='seconds'),
                'sections': validation_entries
            }, vf, ensure_ascii=False, indent=2)

        # If Exhibits A/B/C were not written from TOC, attempt to derive them from Section 4.0 body
        have_exhibits = any(str(p).lower().endswith(f"{os.sep}exhibit_a_required_submission_forms.json") for p in written) or \
                         any((isinstance(p, Path) and p.name.startswith('exhibit_')) or (isinstance(p, str) and 'exhibit_' in str(p)) for p in written)
        # Build quick lookup for Section 4.0
        sec4 = None
        for s in sections:
            if s['type'] == 'section' and str(s['number']).startswith('4'):
                sec4 = s
                break
        if sec4 is not None:
            # Gather lines with page context across section 4.0
            ex_anchor = re.compile(r'\bEXHIBIT\s+"?([A-Z])"?(?:\s*[–\-—:]\s*(.+))?\b', re.IGNORECASE)
            anchors = []
            for pg in range(sec4['start_page'], sec4['end_page'] + 1):
                if pg not in page_map:
                    continue
                lines = page_map[pg]
                start_idx = sec4['start_line'] if pg == sec4['start_page'] else 0
                for idx in range(start_idx, len(lines)):
                    m = ex_anchor.match(lines[idx].strip())
                    if m:
                        anchors.append({
                            'letter': m.group(1).upper(),
                            'name': (m.group(2) or '').strip(),
                            'page': pg,
                            'line': idx
                        })
            anchors.sort(key=lambda a: (a['page'], a['line']))
            # Keep only first occurrence per exhibit letter (A, B, C, ...)
            filtered_anchors = []
            seen_letters = set()
            for a in anchors:
                if a['letter'] in seen_letters:
                    continue
                seen_letters.add(a['letter'])
                filtered_anchors.append(a)
            anchors = filtered_anchors
            # Build exhibits from anchors
            for i, a in enumerate(anchors):
                next_pg = sec4['end_page']
                next_line = None
                if i + 1 < len(anchors):
                    next_pg = anchors[i+1]['page']
                    next_line = anchors[i+1]['line']
                # slice lines from (a.page, a.line) to next anchor (exclusive)
                lines = []
                lines_by_page = []
                for pg in range(a['page'], next_pg + 1):
                    if pg not in page_map:
                        continue
                    cur = page_map[pg]
                    start_line = a['line'] if pg == a['page'] else 0
                    end_line = (next_line if (next_line is not None and pg == next_pg) else len(cur))
                    slice_lines = cur[start_line:end_line]
                    lines.extend(slice_lines)
                    lines_by_page.extend([(pg, L) for L in slice_lines])
                content_text = self._normalize_json_content([ln for ln in lines if ln is not None])
                words = re.split(r'\s+', content_text)
                description = ' '.join(words[0:120]).strip()
                blocks = self._segment_blocks_with_pages(lines_by_page)
                req_items = self._extract_requirements_with_pages(lines_by_page)
                # Exhibit heuristic: for forms and exhibits, still promote bullets with mandate verbs
                existing_texts = set([it['text'].lower() for it in req_items])
                for b in blocks:
                    if b['type'] == 'bullet' and mandate_re.search(b['text']) and b['text'].lower() not in existing_texts:
                        req_items.append({'text': b['text'], 'page': b['page']})
                        existing_texts.add(b['text'].lower())
                coverage_full_set = set([it['text'].lower() for it in req_items])
                # Sentence split
                expanded = []
                for it in req_items:
                    for frag in self._split_requirement_sentences(it['text']):
                        expanded.append({'text': frag, 'page': it['page']})
                dedup = []
                seen_split = set()
                for it in expanded:
                    low = it['text'].lower()
                    if low in seen_split:
                        continue
                    seen_split.add(low)
                    dedup.append(it)
                req_items = dedup
                def make_req_id(letter: str, idx: int, text: str) -> str:
                    base = f"{letter}-{idx:03d}"
                    h = hashlib.md5(text.encode('utf-8')).hexdigest()[:8]
                    return f"REQ-EX-{base}-{h}"
                requirements = []
                req_text_set = set([it['text'].lower() for it in req_items])
                for j, it in enumerate(req_items, 1):
                    req_obj = {
                        'id': make_req_id(a['letter'], j, it['text']),
                        'section_number': sec4['number'],
                        'section_title': f"SECTION {sec4['number']} – {sec4['name']}",
                        'page': it['page'],
                        'text': it['text']
                    }
                    requirements.append(req_obj)
                    # Enrich and index
                    cat, tags = self._categorize_and_tag(req_obj['text'])
                    techs = self._suggest_technologies(req_obj['text'], tags)
                    loe = self._estimate_loe(req_obj['text'], cat, tags, techs)
                    priority = self._priority_for_requirement(req_obj['text'], cat)
                    staffing = self._staffing_mix_for(cat, loe['effort_person_days'])
                    for tname in techs:
                        tech_counter[tname] += 1
                        tech_refs[tname].append(req_obj['id'])
                    category_counter[cat] += 1
                    requirements_index.append({
                        'id': req_obj['id'],
                        'section_number': req_obj['section_number'],
                        'section_title': req_obj['section_title'],
                        'page': req_obj['page'],
                        'text': req_obj['text'],
                        'analysis': {
                            'category': cat,
                            'tags': tags,
                            'technologies': techs,
                            'loe': loe,
                            'priority': priority,
                            'staffing': staffing,
                            'dependencies': [],
                            'risk_notes': None,
                            'status': 'pending'
                        }
                    })
                # Non-requirements for exhibits
                def make_nonreq_id(letter: str, idx: int, text: str) -> str:
                    base = f"{letter}-{idx:03d}"
                    h = hashlib.md5(text.encode('utf-8')).hexdigest()[:8]
                    return f"NREQ-EX-{base}-{h}"
                non_requirements = []
                n_idx = 1
                seen_nreq = set()
                for b in blocks:
                    low = b['text'].lower()
                    if low in req_text_set or low in coverage_full_set:
                        continue
                    if low in seen_nreq:
                        continue
                    if b['type'] == 'bullet' and mandate_re.search(b['text']):
                        suspect_rows.append([sec4['number'], f"SECTION {sec4['number']} – {sec4['name']}", b['page'], b['type'], b['text']])
                        continue
                    seen_nreq.add(low)
                    non_requirements.append({
                        'id': make_nonreq_id(a['letter'], n_idx, b['text']),
                        'section_number': sec4['number'],
                        'section_title': f"SECTION {sec4['number']} – {sec4['name']}",
                        'page': b['page'],
                        'text': b['text'],
                        'block_type': b['type']
                    })
                    n_idx += 1
                ex_meta = {
                    'source_file': str(self.pdf_path.name),
                    'section_type': 'exhibit',
                    'section_number': a['letter'],
                    'section_name': a['name'] or '',
                    'section_title': f"EXHIBIT {a['letter']} – {(a['name'] or '').strip()}",
                    'start_page': a['page'],
                    'end_page': next_pg,
                    'created_at': datetime.now().isoformat(timespec='seconds'),
                    'content': content_text,
                    'description': description,
                    'requirements': requirements,
                    'non_requirements': non_requirements
                }
                ex_prefix = f"exhibit_{a['letter'].lower()}"
                ex_fname = safe_filename(f"{ex_prefix}_{a['name'] or 'content'}.json")
                ex_path = out_dir / ex_fname
                with open(ex_path, 'w', encoding='utf-8') as ef:
                    json.dump(ex_meta, ef, ensure_ascii=False, indent=2)
                written.append(ex_path)
                validation_entries.append({
                    'file': str(ex_path),
                    'section_title': ex_meta['section_title'],
                    'section_number': a['letter'],
                    'start_page': a['page'],
                    'end_page': next_pg,
                    'requirements_count': len(requirements),
                    'non_requirements_count': len(non_requirements),
                    'total_blocks': len(blocks)
                })

        # Overwrite validation log to include exhibits as well
        with open(val_path, 'w', encoding='utf-8') as vf:
            json.dump({
                'created_at': datetime.now().isoformat(timespec='seconds'),
                'sections': validation_entries
            }, vf, ensure_ascii=False, indent=2)

        # Write suspect bullets CSV for QA
        if suspect_rows:
            csv_path = val_dir / 'suspect_bullets.csv'
            with open(csv_path, 'w', newline='', encoding='utf-8') as cf:
                writer = csv.writer(cf)
                writer.writerow(['section_number', 'section_title', 'page', 'block_type', 'text'])
                writer.writerows(suspect_rows)

        # Infer simple dependencies and update entries
        deps_map = self._compute_dependencies(requirements_index)
        for r in requirements_index:
            rid = r.get('id')
            r.setdefault('analysis', {})
            r['analysis']['dependencies'] = deps_map.get(rid, [])

        # Write requirements metadata index (for iterative analysis workflows)
        req_meta_path = val_dir / 'requirements_metadata.json'
        with open(req_meta_path, 'w', encoding='utf-8') as rf:
            json.dump({
                'created_at': datetime.now().isoformat(timespec='seconds'),
                'requirements': requirements_index
            }, rf, ensure_ascii=False, indent=2)

        # Write technology inventory and category summary
        tech_inventory = [
            {
                'technology': name,
                'count': tech_counter[name],
                'requirements': tech_refs[name]
            } for name in sorted(tech_counter.keys())
        ]
        with open(val_dir / 'tech_inventory.json', 'w', encoding='utf-8') as tf:
            json.dump({
                'created_at': datetime.now().isoformat(timespec='seconds'),
                'technologies': tech_inventory
            }, tf, ensure_ascii=False, indent=2)

        category_summary = [
            {'category': name, 'count': category_counter[name]}
            for name in sorted(category_counter.keys())
        ]
        with open(val_dir / 'category_summary.json', 'w', encoding='utf-8') as cf:
            json.dump({
                'created_at': datetime.now().isoformat(timespec='seconds'),
                'categories': category_summary
            }, cf, ensure_ascii=False, indent=2)

        # Aggregate staffing roles across requirements and emit roles.json
        role_totals = defaultdict(int)
        role_reqs = defaultdict(list)
        role_techs = defaultdict(set)
        role_cats = defaultdict(set)
        for r in requirements_index:
            a = r.get('analysis', {})
            staffing = a.get('staffing', []) or []
            techs = a.get('technologies', []) or []
            cat = a.get('category')
            for s in staffing:
                role = s.get('role')
                days = int(s.get('effort_person_days') or 0)
                if not role:
                    continue
                role_totals[role] += days
                if r.get('id') and r['id'] not in role_reqs[role]:
                    role_reqs[role].append(r['id'])
                for t in techs:
                    role_techs[role].add(t)
                if cat:
                    role_cats[role].add(cat)

        # Baseline skill templates per role
        role_skill_templates = {
            'NLP Engineer': ['LLMs', 'Prompt Engineering', 'spaCy/NLP pipelines', 'Embeddings/RAG', 'OpenAI/Azure OpenAI APIs', 'Python', 'FastAPI'],
            'Data Engineer': ['Web scraping', 'ETL/ELT', 'Scheduling (cron/Functions)', 'SharePoint/Document APIs', 'Data pipelines', 'Python/SQL', 'Airflow/Prefect'],
            'Backend Engineer': ['API development', 'AuthN/Z', 'Logging/Audit', 'Encryption/TLS', 'Workflow orchestration', 'Python/FastAPI/Node', 'PostgreSQL', 'Redis'],
            'Integrations Engineer': ['Salesforce/Dynamics connectors', 'REST APIs', 'Twilio (SMS/Voice)', 'Social APIs (Meta)', 'OAuth2', 'Postman/Swagger'],
            'DevOps/SRE': ['Azure/AWS', 'Key Vault/Secrets', 'Reverse proxy/Multi-host', 'Monitoring/Telemetry', 'CI/CD', 'IaC', 'Kubernetes', 'Terraform/Bicep'],
            'Frontend/UX': ['Accessibility WCAG 2.1 AA', 'Usability/Content mgmt', 'Responsive UI', 'Design Systems', 'React/TypeScript'],
            'QA Engineer': ['Test automation', 'API/Integration testing', 'Accessibility testing', 'Performance testing', 'Playwright/Pytest'],
            'Project Manager': ['Roadmapping', 'Risk management', 'Jira planning', 'Stakeholder management'],
            'Business Analyst': ['Requirements analysis', 'Process mapping', 'UAT coordination', 'Documentation']
        }

        roles_payload = []
        for role, total_days in sorted(role_totals.items(), key=lambda x: x[1], reverse=True):
            technologies = sorted(list(role_techs[role]))
            categories = sorted(list(role_cats[role]))
            # Compose skills as baseline + technology hints
            skills = list(role_skill_templates.get(role, []))
            # Add prominent techs as skill hints
            tech_hints = [t.split(' (')[0] for t in technologies]
            for hint in tech_hints:
                if hint not in skills and len(skills) < 20:
                    skills.append(hint)
            roles_payload.append({
                'role': role,
                'total_person_days': total_days,
                'categories': categories,
                'technologies': technologies,
                'skills': skills,
                'requirement_count': len(role_reqs[role]),
                'sample_requirements': role_reqs[role][:30]
            })

        with open(val_dir / 'roles.json', 'w', encoding='utf-8') as rjf:
            json.dump({
                'created_at': datetime.now().isoformat(timespec='seconds'),
                'roles': roles_payload
            }, rjf, ensure_ascii=False, indent=2)

        # Also export roles.csv
        roles_csv_path = val_dir / 'roles.csv'
        with open(roles_csv_path, 'w', newline='', encoding='utf-8') as rcf:
            writer = csv.writer(rcf)
            writer.writerow(['role', 'total_person_days', 'categories', 'technologies', 'skills', 'requirement_count'])
            for item in roles_payload:
                writer.writerow([
                    item['role'],
                    item['total_person_days'],
                    '; '.join(item.get('categories', [])),
                    '; '.join(item.get('technologies', [])),
                    '; '.join(item.get('skills', [])),
                    item.get('requirement_count', 0)
                ])

        # Build staffing plan by delivery phase
        phase_split = {
            'Project Manager': {'discovery': 40, 'build': 30, 'hardening': 20, 'release': 10},
            'Business Analyst': {'discovery': 70, 'build': 20, 'hardening': 10, 'release': 0},
            'NLP Engineer': {'discovery': 15, 'build': 65, 'hardening': 15, 'release': 5},
            'Data Engineer': {'discovery': 10, 'build': 70, 'hardening': 15, 'release': 5},
            'Backend Engineer': {'discovery': 10, 'build': 70, 'hardening': 15, 'release': 5},
            'Integrations Engineer': {'discovery': 10, 'build': 70, 'hardening': 15, 'release': 5},
            'DevOps/SRE': {'discovery': 10, 'build': 50, 'hardening': 30, 'release': 10},
            'Frontend/UX': {'discovery': 20, 'build': 60, 'hardening': 15, 'release': 5},
            'QA Engineer': {'discovery': 5, 'build': 35, 'hardening': 50, 'release': 10},
        }
        phases = ['discovery', 'build', 'hardening', 'release']
        phase_role_days = {p: defaultdict(int) for p in phases}
        for r in requirements_index:
            a = r.get('analysis', {})
            staffing = a.get('staffing', []) or []
            for s in staffing:
                role = s.get('role')
                days = int(s.get('effort_person_days') or 0)
                if not role or days <= 0:
                    continue
                mix = phase_split.get(role, {'discovery': 20, 'build': 60, 'hardening': 15, 'release': 5})
                # Allocate proportionally, last phase gets remainder to ensure sum
                remaining = days
                for i, p in enumerate(phases):
                    pct = mix.get(p, 0)
                    if i < len(phases) - 1:
                        alloc = round(days * pct / 100)
                        remaining -= alloc
                    else:
                        alloc = remaining
                    phase_role_days[p][role] += max(0, alloc)

        # Export phase staffing JSON
        phase_json = []
        for p in phases:
            roles_list = [
                {'role': role, 'total_person_days': days}
                for role, days in sorted(phase_role_days[p].items(), key=lambda x: x[1], reverse=True)
            ]
            phase_json.append({'phase': p, 'roles': roles_list})
        with open(val_dir / 'phase_staffing.json', 'w', encoding='utf-8') as psf:
            json.dump({
                'created_at': datetime.now().isoformat(timespec='seconds'),
                'phases': phase_json
            }, psf, ensure_ascii=False, indent=2)

        # Export phase staffing CSV
        with open(val_dir / 'phase_staffing.csv', 'w', newline='', encoding='utf-8') as psc:
            writer = csv.writer(psc)
            writer.writerow(['phase', 'role', 'total_person_days'])
            for p in phases:
                for role, days in sorted(phase_role_days[p].items(), key=lambda x: x[1], reverse=True):
                    writer.writerow([p, role, days])

        # Write consolidated project plan CSV
        plan_path = val_dir / 'project_plan.csv'
        with open(plan_path, 'w', newline='', encoding='utf-8') as pf:
            writer = csv.writer(pf)
            writer.writerow([
                'id', 'section_number', 'section_title', 'page', 'text',
                'category', 'tags', 'technologies', 'loe_size', 'loe_person_days', 'loe_confidence',
                'priority', 'staffing', 'dependencies'
            ])
            for r in requirements_index:
                analysis = r.get('analysis', {})
                tags = analysis.get('tags', []) or []
                techs = analysis.get('technologies', []) or []
                loe = analysis.get('loe', {}) or {}
                staffing = analysis.get('staffing', []) or []
                staffing_str = '; '.join([f"{s['role']}:{s.get('effort_person_days', 0)}d" for s in staffing])
                deps = analysis.get('dependencies', []) or []
                writer.writerow([
                    r.get('id'),
                    r.get('section_number'),
                    r.get('section_title'),
                    r.get('page'),
                    r.get('text'),
                    analysis.get('category'),
                    '; '.join(tags),
                    '; '.join(techs),
                    (loe.get('size') if isinstance(loe, dict) else None),
                    (loe.get('effort_person_days') if isinstance(loe, dict) else None),
                    (loe.get('confidence') if isinstance(loe, dict) else None),
                    analysis.get('priority'),
                    staffing_str,
                    '; '.join(deps)
                ])

        # Write JIRA-importable CSV
        jira_path = val_dir / 'jira_export.csv'
        def map_priority(p):
            return 'High' if p == 'must-have' else 'Medium' if p == 'should-have' else 'Low'
        with open(jira_path, 'w', newline='', encoding='utf-8') as jf:
            writer = csv.writer(jf)
            writer.writerow([
                'Project Key', 'Issue Type', 'Summary', 'Description', 'Priority',
                'Labels', 'Components', 'Original Estimate', 'Dependencies', 'External ID'
            ])
            for r in requirements_index:
                a = r.get('analysis', {})
                pr = a.get('priority') or 'should-have'
                pr_jira = map_priority(pr)
                labels = [a.get('category')] + (a.get('tags') or [])
                labels = [x for x in labels if x]
                components = a.get('technologies') or []
                loe = a.get('loe') or {}
                est_hours = None
                if isinstance(loe, dict) and isinstance(loe.get('effort_person_days'), int):
                    est_hours = loe.get('effort_person_days') * 8
                # Build description
                desc_parts = [
                    f"Requirement ID: {r.get('id')}",
                    f"Section: {r.get('section_title')} (#{r.get('section_number')}, p.{r.get('page')})",
                    f"Text: {r.get('text')}",
                    f"Category: {a.get('category')} | Tags: {', '.join(a.get('tags') or [])}",
                    f"Technologies: {', '.join(components)}",
                    f"LOE: {loe.get('size')} ~ {loe.get('effort_person_days')} person-days (confidence {loe.get('confidence')})",
                ]
                staffing = a.get('staffing') or []
                if staffing:
                    staff_str = ', '.join([f"{s.get('role')}: {s.get('effort_person_days')}d" for s in staffing])
                    desc_parts.append(f"Staffing: {staff_str}")
                deps = a.get('dependencies') or []
                if deps:
                    desc_parts.append(f"Dependencies: {', '.join(deps)}")
                description = '\n'.join(desc_parts)
                # Summary capped
                text = (r.get('text') or '').strip()
                summary = (text[:120] + '…') if len(text) > 120 else text
                writer.writerow([
                    'DORALBOT', 'Task', summary, description, pr_jira,
                    ' '.join(labels), '; '.join(components), est_hours, '; '.join(deps), r.get('id')
                ])

        return written
    def identify_sections(self, text):
        """Identify and extract sections from the RFP text using line-by-line header detection."""
        lines = text.split('\n')
        # Patterns for section headers
        header_patterns = [
            # 1., 1.1., 2) etc., followed by ALL CAPS or Title Case words
            (re.compile(r'^\s*(\d+(?:\.\d+)*)[\.)]?\s+([A-Z][A-Z \-/&]+)$'), 'NUMBERED'),
            # Roman numeral I., II), etc.
            (re.compile(r'^\s*([IVXLCDM]+)[\.)]?\s+([A-Z][A-Z \-/&]+)$'), 'ROMAN'),
            # ALL CAPS headers (minimum length)
            (re.compile(r'^[A-Z][A-Z \-/&]{3,}$'), 'ALL_CAPS'),
            # Section/Part/Article N: Title
            (re.compile(r'^(SECTION|PART|CHAPTER|ARTICLE)\s*\d*[:\-]?\s*([A-Z][A-Z \-/&]+)$', re.IGNORECASE), 'NAMED'),
            # Common titles in Title Case
            (re.compile(r'^(Project Overview|Introduction|Background|Scope of Work|Deliverables|Technical Requirements|Timeline|Schedule|Budget|Pricing|Evaluation Criteria|Submission Requirements|Terms and Conditions|Contact Information|Appendices)$', re.IGNORECASE), 'COMMON'),
        ]
        
        def normalize_header(hdr: str) -> str:
            hdr = re.sub(r'\s+', ' ', hdr).strip().strip('.:').upper()
            return hdr
        
        self.sections = {'PREAMBLE': []}
        current = 'PREAMBLE'
        for raw in lines:
            line = raw.strip()
            if not line or line.startswith('--- Page'):
                continue
            matched = False
            for patt, kind in header_patterns:
                m = patt.match(line)
                if m:
                    # Build a readable section name
                    if kind in ('NUMBERED', 'ROMAN') and len(m.groups()) >= 2:
                        header_text = f"{m.group(1)} {m.group(2)}"
                    elif kind == 'NAMED' and len(m.groups()) >= 2:
                        header_text = f"{m.group(1)} {m.group(2)}"
                    else:
                        header_text = m.group(0)
                    header_text = normalize_header(header_text)
                    current = header_text
                    if current not in self.sections:
                        self.sections[current] = []
                    matched = True
                    break
            if not matched:
                self.sections[current].append(line)
        
        # Cleanup: remove empty sections and very small noise sections (except preamble)
        cleaned = {}
        for key, content in self.sections.items():
            text_len = len(' '.join(content).split())
            if key != 'PREAMBLE' and text_len < 10:
                continue
            cleaned[key] = content
        # If still only preamble, fall back to heuristic
        self.sections = cleaned if len(cleaned) > 1 else {'PREAMBLE': self.sections.get('PREAMBLE', [])}
        if len(self.sections) <= 1:
            self._fallback_section_identification(text)
        return self.sections
    
    def _fallback_section_identification(self, text):
        """Fallback method for section identification when the main method fails."""
        print("Falling back to simpler section identification...")
        
        # Reset sections
        self.sections = {'PREAMBLE': []}
        current_section = 'PREAMBLE'
        
        # Look for all-caps lines that might be section headers
        lines = text.split('\n')
        
        for line in lines:
            line = line.strip()
            if not line:
                continue
                
            # Check if this looks like a section header
            if (len(line) < 100 and 
                sum(1 for c in line if c.isupper()) / max(1, len(line)) > 0.7):
                # This looks like a section header
                current_section = line.strip('.: ').upper()
                if current_section not in self.sections:
                    self.sections[current_section] = []
            else:
                if current_section not in self.sections:
                    self.sections[current_section] = []
                self.sections[current_section].append(line)
        
        # Clean up - remove sections with very few words
        self.sections = {k: v for k, v in self.sections.items() 
                        if len(' '.join(v).split()) > 10 or k == 'PREAMBLE'}
    
    def analyze_content(self):
        """Analyze the content for key information."""
        analysis = {
            'project_overview': "",
            'key_requirements': [],
            'timeline': "",
            'budget_info': "",
            'evaluation_criteria': [],
            'submission_deadline': "",
            'contact_info': ""
        }
        
        # Look for key information in each section
        for section, content in self.sections.items():
            section_text = ' '.join(content)
            # Helper: merge wrapped bullet points into full items
            def merge_bullets(lines):
                items = []
                current = []
                bullet_start = re.compile(r"^(?:[-*•]\s+|\d+[\.)]\s+|[A-Za-z][\.)]\s+)")
                for ln in lines:
                    s = ln.strip()
                    if not s:
                        if current:
                            items.append(' '.join(current))
                            current = []
                        continue
                    if bullet_start.match(s):
                        # start new bullet
                        if current:
                            items.append(' '.join(current))
                        current = [s]
                    else:
                        # continuation of current bullet
                        if current:
                            current.append(s)
                        else:
                            # not a bullet, treat as standalone line
                            items.append(s)
                            current = []
                if current:
                    items.append(' '.join(current))
                return items
            
            # Project overview (usually in introduction/background)
            if 'introduction' in section.lower() or 'background' in section.lower() or 'project overview' in section.lower():
                analysis['project_overview'] = ' '.join(section_text.split()[:300]) + '...'
            
            # Key requirements (technical requirements or scope of work)
            if 'technical' in section.lower() or 'scope' in section.lower():
                # Extract only real bullets/numbered items (ignore standalone lines)
                bullet_start = re.compile(r'^(?:[-*•]\s+|\d+[\.)]\s+|[A-Za-z][\.)]\s+)')
                items = []
                current = []
                for ln in content:
                    s = ln.strip()
                    if not s:
                        if current:
                            items.append(' '.join(current))
                            current = []
                        continue
                    if bullet_start.match(s):
                        # close previous and start new
                        if current:
                            items.append(' '.join(current))
                        current = [s]
                    else:
                        # continuation only if a bullet is open
                        if current:
                            current.append(s)
                if current:
                    items.append(' '.join(current))
                # clean and add limited number of bullets
                for item in items:
                    cleaned = re.sub(r'^(?:[-*•]\s+|\d+[\.)]\s+|[A-Za-z][\.)]\s+)', '', item).strip()
                    if len(cleaned) < 3:
                        continue
                    analysis['key_requirements'].append(cleaned)
                    if len(analysis['key_requirements']) >= 12:
                        break
            
            # Timeline information (prefer single paragraph to avoid chopped lines)
            if 'timeline' in section.lower() or 'schedule' in section.lower():
                analysis['timeline'] = ' '.join(section_text.split())
            
            # Budget information (prefer single paragraph to avoid chopped lines)
            if 'budget' in section.lower() or 'pricing' in section.lower():
                analysis['budget_info'] = ' '.join(section_text.split())
            
            # Evaluation criteria
            if 'evaluation' in section.lower():
                items = merge_bullets(content)
                for it in items:
                    # keep raw, but prefer lines with weights/points
                    if re.search(r'\b(\d+\s*points?|percent|%)\b', it, re.IGNORECASE):
                        analysis['evaluation_criteria'].append(it)
                if not analysis['evaluation_criteria']:
                    # fallback to first few items
                    analysis['evaluation_criteria'].extend(items[:10])
            
            # Submission deadline
            if not analysis['submission_deadline']:
                deadline_match = re.search(r'(?:deadline|due|submission).*?(?:jan(?:uary)?|feb(?:ruary)?|mar(?:ch)?|apr(?:il)?|may|jun(?:e)?|jul(?:y)?|aug(?:ust)?|sep(?:tember)?|oct(?:ober)?|nov(?:ember)?|dec(?:ember)?)\s+\d{1,2}(?:st|nd|rd|th)?,?\s+\d{4}', 
                                         section_text, re.IGNORECASE)
                if deadline_match:
                    analysis['submission_deadline'] = deadline_match.group(0)
            
            # Contact information
            if 'contact' in section.lower() and not analysis['contact_info']:
                email_match = re.search(r'\b[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Z|a-z]{2,}\b', section_text)
                if email_match:
                    analysis['contact_info'] = f"Email: {email_match.group(0)}"
                else:
                    analysis['contact_info'] = ' '.join(content[:5])
        
        # Global fallbacks
        full_text = ' '.join(' '.join(v) for v in self.sections.values())
        if not analysis['contact_info']:
            email_match = re.search(r'\b[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Z|a-z]{2,}\b', full_text)
            if email_match:
                analysis['contact_info'] = f"Email: {email_match.group(0)}"
        if not analysis['submission_deadline']:
            deadline_match = re.search(r'(?:deadline|due|submission).*?(?:jan(?:uary)?|feb(?:ruary)?|mar(?:ch)?|apr(?:il)?|may|jun(?:e)?|jul(?:y)?|aug(?:ust)?|sep(?:tember)?|oct(?:ober)?|nov(?:ember)?|dec(?:ember)?)\s+\d{1,2}(?:st|nd|rd|th)?,?\s+\d{4}', full_text, re.IGNORECASE)
            if deadline_match:
                analysis['submission_deadline'] = deadline_match.group(0)

        return analysis
    
    def generate_report(self, analysis):
        """Generate a markdown report of the analysis."""
        report = "# RFP Analysis Report\n\n"
        wrap_width = 100
        def wrap_para(txt: str) -> str:
            return textwrap.fill(txt, width=wrap_width)
        def wrap_bullet(txt: str) -> str:
            return textwrap.fill(txt, width=wrap_width, initial_indent='- ', subsequent_indent='  ')
        def wrap_enum(n: int, txt: str) -> str:
            prefix = f"{n}. "
            return textwrap.fill(txt, width=wrap_width, initial_indent=prefix, subsequent_indent='   ')
        
        # Add metadata
        report += f"## Document Information\n"
        report += f"- **Document:** {self.pdf_path.name}\n"
        report += f"- **Analysis Date:** {datetime.now().strftime('%Y-%m-%d %H:%M:%S')}\n"
        report += f"- **Total Sections Identified:** {len(self.sections)}\n\n"

        # Sections overview by top-level headers (if available)
        if getattr(self, 'top_level_sections', None):
            report += "## Top-Level Sections (by TOC headers)\n\n"
            for s in self.top_level_sections:
                title = f"Section {s['number']} – {s['name']}" if s['type'] == 'section' else f"Exhibit {s['number']} – {s['name']}"
                report += f"- {title} (pages {s['start_page']}–{s['end_page']})\n"
            report += "\n"
        
        # Add project overview
        if analysis['project_overview']:
            report += "## Project Overview\n\n"
            report += wrap_para(analysis['project_overview']) + "\n\n"
        
        # Add key requirements
        if analysis['key_requirements']:
            report += "## Key Requirements\n\n"
            for req in analysis['key_requirements'][:12]:
                req_display = re.sub(r'^(?:[-*•]\s+)+', '', req).strip()
                report += wrap_bullet(req_display) + "\n"
            report += "\n"
        
        # Add timeline information
        if analysis['timeline']:
            report += "## Timeline Information\n\n"
            # timeline could be multiple lines; wrap each line as a bullet for readability
            lines = [ln.strip() for ln in analysis['timeline'].splitlines() if ln.strip()]
            if len(lines) <= 1:
                report += wrap_para(analysis['timeline']) + "\n\n"
            else:
                for ln in lines[:20]:
                    report += wrap_bullet(ln) + "\n"
                report += "\n"
        
        # Add budget information
        if analysis['budget_info']:
            report += "## Budget Information\n\n"
            lines = [ln.strip() for ln in analysis['budget_info'].splitlines() if ln.strip()]
            if len(lines) <= 1:
                report += wrap_para(analysis['budget_info']) + "\n\n"
            else:
                for ln in lines[:20]:
                    report += wrap_bullet(ln) + "\n"
                report += "\n"
        
        # Add evaluation criteria
        if analysis['evaluation_criteria']:
            report += "## Evaluation Criteria\n\n"
            for i, criteria in enumerate(analysis['evaluation_criteria'][:10], 1):
                crit = re.sub(r'^(?:\d+\.|[-*•])\s*', '', criteria).strip()
                report += wrap_enum(i, crit) + "\n"
            report += "\n"
        
        # Add submission deadline
        if analysis['submission_deadline']:
            report += "## Submission Deadline\n\n"
            report += f"**{analysis['submission_deadline']}**\n\n"
        
        # Add contact information
        if analysis['contact_info']:
            report += "## Contact Information\n\n"
            report += wrap_para(analysis['contact_info']) + "\n\n"
        
        # Save the report
        report_path = self.output_dir / "rfp_analysis_report.md"
        with open(report_path, 'w', encoding='utf-8') as f:
            f.write(report)
        
        return report_path
    
    def save_sections(self):
        """Save each section to a separate file."""
        sections_dir = self.output_dir / "sections"
        sections_dir.mkdir(exist_ok=True)
        
        index = []
        errors = []
        for section, content in self.sections.items():
            try:
                # Create a safe filename
                safe_name = re.sub(r'[^\w\s-]', '', section).strip().lower()
                safe_name = re.sub(r'[-\s]+', '_', safe_name)
                if not safe_name:
                    safe_name = 'section'
                file_path = sections_dir / f"{safe_name}.txt"
                # If duplicate names occur, append a counter
                counter = 1
                original_path = file_path
                while file_path.exists():
                    file_path = sections_dir / f"{safe_name}_{counter}.txt"
                    counter += 1
                # Save the section content
                with open(file_path, 'w', encoding='utf-8') as f:
                    f.write('\n'.join(content))
                index.append({
                    'section': section,
                    'file': str(file_path),
                    'words': len(' '.join(content).split()),
                    'lines': len(content)
                })
            except Exception as e:
                errors.append({'section': section, 'error': str(e)})
                continue
        # Write an index file for diagnostics
        index_path = self.output_dir / 'sections_index.json'
        with open(index_path, 'w', encoding='utf-8') as f:
            json.dump(index, f, indent=2)
        if errors:
            err_path = self.output_dir / 'sections_save_errors.log'
            with open(err_path, 'w', encoding='utf-8') as f:
                for err in errors:
                    f.write(f"Section: {err['section']}\nError: {err['error']}\n\n")
    
    def run_analysis(self):
        """Run the complete RFP analysis."""
        print("Starting RFP analysis...")
        
        try:
            # Extract text from PDF
            print("\n1. Extracting text from PDF...")
            text = self.extract_text_from_pdf()
            print(f"   - Extracted {len(text)} characters of text")
            
            # Clean and process the text
            print("\n2. Cleaning text...")
            clean_text = self.clean_text(text)
            print(f"   - Cleaned text length: {len(clean_text)} characters")
            
            # Save the cleaned text for debugging
            debug_text_path = self.output_dir / "debug_cleaned_text.txt"
            with open(debug_text_path, 'w', encoding='utf-8') as f:
                f.write(clean_text)
            print(f"   - Cleaned text saved to: {debug_text_path}")
            
            # Identify sections
            print("\n3. Identifying sections...")
            sections = self.identify_sections(clean_text)
            print(f"   - Identified {len(sections)} sections")
            for i, (section, content) in enumerate(sections.items(), 1):
                word_count = len(' '.join(content).split())
                print(f"     {i}. {section} ({word_count} words)")
            
            # Analyze content
            print("\n4. Analyzing content...")
            analysis = self.analyze_content()
            
            # Identify top-level sections by TOC early so report can include them
            print("\n5. Identifying top-level sections by TOC headers...")
            top_level = self.identify_top_level_sections(text)
            self.top_level_sections = top_level['sections']

            # Generate and save the report
            print("\n6. Generating report...")
            report_path = self.generate_report(analysis)
            
            # Save individual sections
            print("\n7. Saving sections...")
            self.save_sections()

            # Save JSON (RAG-ready)
            print("\n8. Saving top-level sections as JSON...")
            json_paths = self.save_top_level_sections_json(top_level)
            print(f"   - Saved {len(json_paths)} top-level section JSON files to {self.output_dir / 'sections_json'}")
            
            print(f"\nAnalysis complete!")
            print(f"- Report: {report_path}")
            print(f"- Sections: {self.output_dir / 'sections'}")
            print(f"- Sections JSON: {self.output_dir / 'sections_json'}")
            
        except Exception as e:
            import traceback
            error_msg = f"\nError during analysis: {str(e)}\n\n{traceback.format_exc()}"
            print(error_msg)
            
            # Save error to file
            error_path = self.output_dir / "analysis_error.log"
            with open(error_path, 'w', encoding='utf-8') as f:
                f.write(error_msg)
            print(f"\nError details saved to: {error_path}")
            
            raise

if __name__ == "__main__":
    # CLI arguments for portability
    parser = argparse.ArgumentParser(description="Analyze an RFP PDF and generate planning artifacts.")
    parser.add_argument("--pdf", dest="pdf", help="Path to the RFP PDF file. If omitted, defaults to '<repo_root>/ITN Solicitation Document.PDF'", default=None)
    parser.add_argument("--out", dest="out", help="Output directory for analysis artifacts. Defaults to '<repo_root>/rfp_analysis'", default=None)
    args = parser.parse_args()

    # Set up paths
    script_dir = Path(__file__).parent
    pdf_path = Path(args.pdf) if args.pdf else (script_dir.parent / "ITN Solicitation Document.PDF")
    
    # Run the analysis
    analyzer = RFPAnalyzer(pdf_path)
    if args.out:
        analyzer.output_dir = Path(args.out)
        analyzer.output_dir.mkdir(exist_ok=True)
    analyzer.run_analysis()

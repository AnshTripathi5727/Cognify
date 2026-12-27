import streamlit as st
from google import genai
from openai import OpenAI
from xhtml2pdf import pisa
from pypdf import PdfReader, PdfWriter
import io
import os
import re
import json
import time
import html
from dotenv import load_dotenv

# Load API keys automatically from local .env file
load_dotenv()

# --- 1. PAGE SETUP & CUSTOM CSS ---
st.set_page_config(
    page_title="Cognify | AI Lecture Assistant",
    page_icon="🧠",
    layout="wide"
)

st.markdown(
    """
    <style>
    @import url('https://fonts.googleapis.com/css2?family=Inter:wght@400;500;600;700;800&display=swap');

    html, body, [class*="css"] {
        font-family: 'Inter', -apple-system, BlinkMacSystemFont, 'Segoe UI', Roboto, sans-serif;
        font-weight: 500;
    }
    .main-header {
        font-size: 2.6rem;
        color: #6366F1;
        font-weight: 800;
        margin-bottom: 0px;
    }
    .sub-text {
        font-size: 1.05rem;
        font-weight: 500;
        margin-bottom: 20px;
    }
    .external-box {
        background-color: #F8FAFC;
        border: 1px solid #CBD5E1;
        padding: 18px;
        border-radius: 10px;
        margin-bottom: 20px;
        color: #0F172A !important;
    }
    .external-box h3, .external-box p {
        color: #0F172A !important;
    }
    .external-box a {
        color: #4338CA !important;
    }
    .stButton>button {
        background-color: #4F46E5;
        color: white;
        border-radius: 8px;
        font-weight: 600;
        padding: 0.5rem 1rem;
        border: none;
    }
    .stButton>button:hover {
        background-color: #4338CA;
        color: white;
    }
    </style>
    """,
    unsafe_allow_html=True
)


# --- 2. SANITIZE RAW LATEX, SCRAP MARKERS & SYMBOL GLITCHES ---
def clean_math_to_readable(text: str) -> str:
    """
    Convert accidental LaTeX or garbled symbol expressions into clean, readable math
    and fix common unit, current-variable ('1' vs 'I'), and delimiter glitches.
    """
    # Remove accidental prompt/section markers
    text = re.sub(r"={2,}\s*[A-Z_]+\s*={2,}", "", text)

    # Strip $$ and $ delimiters
    text = re.sub(r"\$\$(.*?)\$\$", lambda m: m.group(1), text, flags=re.DOTALL)
    text = re.sub(r"\$([^$\n]+?)\$", lambda m: m.group(1), text)

    # Remove duplicate "Formula: Formula:" labels
    text = re.sub(r"(?i)\bFormula:\s*Formula:\s*", "Formula: ", text)

    # Replace \text{...}, \mathrm{...}, \mathbf{...}, \mathbb{...}, \mathcal{...}
    for _ in range(3):
        text = re.sub(
            r"\\(?:text|mathrm|mathbf|textbf|mathit|mathbb|mathcal)\{([^{}]*)\}",
            r"\1",
            text
        )

    # Replace \frac{a}{b} and bare frac{a}{b} -> (a / b)
    for _ in range(4):
        text = re.sub(r"\\?frac\{([^{}]*)\}\{([^{}]*)\}", r"(\1 / \2)", text)

    # Replace \sqrt{x} -> √(x)
    text = re.sub(r"\\?sqrt\{([^{}]*)\}", r"√(\1)", text)

    replacements = {
        r"\times": "×",
        r"\cdot": "·",
        r"\div": "÷",
        r"\pm": "±",
        r"\mp": "∓",
        r"\sum": "∑",
        r"\int": "∫",
        r"\infty": "∞",
        r"\approx": "≈",
        r"\neq": "≠",
        r"\leq": "≤",
        r"\geq": "≥",
        r"\propto": "∝",
        r"\rightarrow": "→",
        r"\leftarrow": "←",
        r"\Rightarrow": "⇒",
        r"\implies": "⇒",
        r"\leftrightarrow": "↔",
        r"\perp": "⊥",
        r"\degree": "°",
        r"\Omega": "Ω",
        r"\omega": "ω",
        r"\alpha": "α",
        r"\beta": "β",
        r"\gamma": "γ",
        r"\delta": "δ",
        r"\Delta": "Δ",
        r"\theta": "θ",
        r"\lambda": "λ",
        r"\mu": "μ",
        r"\pi": "π",
        r"\rho": "ρ",
        r"\sigma": "σ",
        r"\phi": "φ",
        r"\varepsilon": "ε",
        r"\left(": "(",
        r"\right)": ")",
        r"\left[": "[",
        r"\right]": "]",
        r"\left|": "|",
        r"\right|": "|",
        r"\left": "",
        r"\right": "",
        r"\quad": "  ",
        r"\qquad": "   ",
        r"\,": " ",
        r"\;": " ",
        r"\!": "",
        r"\_": "_",
    }
    for latex_cmd, uni_char in replacements.items():
        text = text.replace(latex_cmd, uni_char)

    text = text.replace("^{2}", "²").replace("^2", "²")
    text = text.replace("^{3}", "³").replace("^3", "³")
    text = re.sub(r"_\{([^{}]+)\}", r"_\1", text)
    text = re.sub(r"\^\{([^{}]+)\}", r"^(\1)", text)
    text = re.sub(r"\\([a-zA-Z]+)", r"\1", text)

    # Fix common current 'I' vs '1' glitches
    text = re.sub(r"\bElectric Current\s*\(\s*1\s*\)", "Electric Current (I)", text)
    text = re.sub(r"\bt\s*=\s*Q\s*[÷/]\s*1\b", "t = Q / I", text)
    text = re.sub(r"\b1_([1-9])\b", r"I_\1", text)
    text = re.sub(r"\bTH\s*=\s*([0-9.]+)\s*S\b", r"R_TH = \1 Ω", text)

    # Clean broken trailing slashes like "= 4/" or "= 0.043/"
    text = re.sub(r"=\s*([0-9.]+)\s*/\s*([.;,)\n]|$)", r"= \1\2", text)

    # Safe deterministic text-cleanup fixes
    text = re.sub(r"\bUser Input scanf\)", "User Input (scanf)", text)
    text = text.replace("■[IMPORTANT]:", "⭐ [IMPORTANT]:")
    text = re.sub(r"(?im)^\s*Unit:\s*N/A\s*$\n?", "", text)

    return text


# --- 3. HIERARCHICAL MARKDOWN-TO-HTML PARSER (PDF EXPORT) ---
def format_inline_styles(text: str) -> str:
    """Clean math, escape HTML safely, and preserve bold lead-ins and clean punctuation."""
    cleaned = clean_math_to_readable(text.strip())
    escaped = html.escape(cleaned)
    escaped = re.sub(r"\*\*(.+?)\*\*", r"<b>\1</b>", escaped)
    escaped = re.sub(r"__(.+?)__", r"<b>\1</b>", escaped)
    escaped = re.sub(r"`([^`]+?)`", r"<code>\1</code>", escaped)
    return escaped


def render_markdown_table(table_lines: list[str]) -> str:
    """Convert contiguous Markdown pipe table lines into a clean, well-aligned HTML table."""
    parsed_rows = []
    for line in table_lines:
        row_str = line.strip().strip("|")
        cells = [c.strip() for c in row_str.split("|")]
        if all(re.match(r"^:?-{2,}:?$", c.replace(" ", "")) for c in cells if c):
            continue
        parsed_rows.append(cells)

    if not parsed_rows:
        return ""

    num_cols = max(len(r) for r in parsed_rows)
    html_parts = ["<table class='clean-table'>"]

    for r_idx, row in enumerate(parsed_rows):
        padded = row + [""] * (num_cols - len(row))
        if r_idx == 0:
            html_parts.append("<thead><tr>")
            for cell in padded:
                html_parts.append(f"<th>{format_inline_styles(cell)}</th>")
            html_parts.append("</tr></thead><tbody>")
        else:
            html_parts.append("<tr>")
            for cell in padded:
                html_parts.append(f"<td>{format_inline_styles(cell)}</td>")
            html_parts.append("</tr>")

    html_parts.append("</tbody></table>")
    return "\n".join(html_parts)


def convert_markdown_to_html(text: str) -> str:
    """
    Convert multi-level headings (##, ###, ####), paragraphs, formula boxes,
    HTML tables, symbolic diagram blocks, solved numerical blocks, and nested bullets into PDF HTML.
    """
    html_lines = []
    list_stack = []
    in_diagram_block = False
    diagram_buffer = []
    table_buffer = []
    in_solved_block = False
    solved_buffer = []

    def close_lists_to_level(target_level: int):
        while list_stack and list_stack[-1] >= target_level:
            html_lines.append("</ul>")
            list_stack.pop()

    def flush_diagram():
        nonlocal in_diagram_block, diagram_buffer
        if in_diagram_block:
            content = "\n".join(diagram_buffer)
            cleaned_diag = html.escape(clean_math_to_readable(content))
            html_lines.append(f"<pre class='diagram-box'>{cleaned_diag}</pre>")
            in_diagram_block = False
            diagram_buffer = []

    def flush_table():
        nonlocal table_buffer
        if table_buffer:
            html_lines.append(render_markdown_table(table_buffer))
            table_buffer = []

    def flush_solved():
        nonlocal in_solved_block, solved_buffer
        if in_solved_block:
            formatted_lines = [format_inline_styles(l) for l in solved_buffer if l.strip()]
            html_lines.append(f"<div class='solved-box'>{'<br>'.join(formatted_lines)}</div>")
            in_solved_block = False
            solved_buffer = []

    for raw_line in text.split("\n"):
        stripped = raw_line.strip()

        if stripped.startswith("```"):
            flush_table()
            flush_solved()
            close_lists_to_level(0)
            if not in_diagram_block:
                in_diagram_block = True
                diagram_buffer = []
            else:
                flush_diagram()
            continue

        if in_diagram_block:
            diagram_buffer.append(raw_line.rstrip())
            continue

        if stripped.startswith("|") and stripped.endswith("|") and stripped.count("|") >= 2:
            flush_solved()
            close_lists_to_level(0)
            table_buffer.append(stripped)
            continue
        elif table_buffer:
            flush_table()

        if stripped in ("===PAGE_BREAK===", "<pdf:nextpage />"):
            flush_solved()
            close_lists_to_level(0)
            html_lines.append("<pdf:nextpage />")
            continue

        if stripped == "---":
            flush_solved()
            close_lists_to_level(0)
            html_lines.append("<hr style='border: none; border-top: 1px solid #E2E8F0; margin: 12px 0;'>")
            continue

        if not stripped:
            flush_solved()
            close_lists_to_level(0)
            html_lines.append("<div style='height: 4px;'></div>")
            continue

        if stripped.startswith(("# ", "## ", "### ", "#### ")):
            flush_solved()
            close_lists_to_level(0)
            if stripped.startswith("#### "):
                html_lines.append(f"<h4>{format_inline_styles(stripped[5:])}</h4>")
            elif stripped.startswith("### "):
                html_lines.append(f"<h3>{format_inline_styles(stripped[4:])}</h3>")
            elif stripped.startswith("## "):
                html_lines.append(f"<h2>{format_inline_styles(stripped[3:])}</h2>")
            else:
                html_lines.append(f"<h2>{format_inline_styles(stripped[2:])}</h2>")
            continue

        if re.match(r"^(\*\*)?(Solved Question|Solved Numerical|Solved Example)", stripped, re.IGNORECASE):
            flush_solved()
            close_lists_to_level(0)
            in_solved_block = True
            solved_buffer = [stripped]
            continue

        if in_solved_block:
            if (
                re.match(r"^(\*\*)?(Given|Formula|Step|Steps|Calculation|Solution|Final Answer|Answer)\b", stripped, re.IGNORECASE)
                or stripped.startswith(("- ", "• ", "* "))
                or re.match(r"^\d+\.", stripped)
            ):
                clean_step = re.sub(r"^([-•*])\s+", "• ", stripped)
                solved_buffer.append(clean_step)
                continue
            else:
                flush_solved()

        expanded = raw_line.replace("\t", "    ")
        indent_spaces = len(expanded) - len(expanded.lstrip(" "))

        if re.match(r"^([-•*])\s+", stripped):
            bullet_raw = re.sub(r"^([-•*])\s+", "", stripped)
            bullet_html = format_inline_styles(bullet_raw)

            depth = min(indent_spaces // 2, 2)

            if not list_stack or depth > list_stack[-1]:
                css_cls = "nested-ul" if list_stack else "primary-ul"
                html_lines.append(f"<ul class='{css_cls}'>")
                list_stack.append(depth)
            elif depth < list_stack[-1]:
                close_lists_to_level(depth + 1)
                if not list_stack:
                    html_lines.append("<ul class='primary-ul'>")
                    list_stack.append(depth)

            if "[IMPORTANT]" in bullet_raw or "⭐" in bullet_raw:
                html_lines.append(f"<li class='important-item'>{bullet_html}</li>")
            elif bullet_raw.startswith(("Example:", "**Example:**", "Meaning:", "**Meaning:**")):
                html_lines.append(f"<li class='detail-item'>{bullet_html}</li>")
            else:
                html_lines.append(f"<li>{bullet_html}</li>")
        else:
            close_lists_to_level(0)
            para_html = format_inline_styles(stripped)
            if "[IMPORTANT]" in stripped or "⭐" in stripped:
                html_lines.append(f"<p class='important-box'>{para_html}</p>")
            elif re.match(r"^(\*\*)?(Formula|Equation)\b", stripped, re.IGNORECASE):
                html_lines.append(f"<div class='formula-box'>{para_html}</div>")
            else:
                html_lines.append(f"<p>{para_html}</p>")

    flush_diagram()
    flush_table()
    flush_solved()
    close_lists_to_level(0)
    return "\n".join(html_lines)


def build_system_pdf(detailed_notes: str, questions_section: str, cram_sheet: str) -> bytes:
    """Build a multi-page system-generated PDF with aligned tables, symbolic diagrams, clean math, and crisp text."""
    full_document_md = (
        f"## Section 1: Comprehensive Lecture Notes & Solved Problems\n{detailed_notes}\n\n"
        f"===PAGE_BREAK===\n"
        f"## Section 2: Practice Questions & Answers\n{questions_section}\n\n"
        f"===PAGE_BREAK===\n"
        f"## Section 3: 5-Minute Exam Cram Sheet\n{cram_sheet}"
    )
    html_body = convert_markdown_to_html(full_document_md)

    css_styling = """
    @page {
        size: a4;
        margin: 1.6cm;
        @frame footer_frame {
            -pdf-frame-content: footer_content;
            bottom: 0.7cm;
            left: 1.6cm;
            right: 1.6cm;
            height: 0.7cm;
        }
    }
    body {
        background-color: #FFFFFF;
        font-family: 'Helvetica', 'Arial', sans-serif;
        font-size: 10pt;
        font-weight: 500;
        color: #111827;
        line-height: 1.5;
    }
    h1 {
        color: #1E1B4B;
        font-size: 17pt;
        font-weight: bold;
        margin-bottom: 12px;
        border-bottom: 2.5px solid #4F46E5;
        padding-bottom: 5px;
    }
    h2 {
        color: #312E81;
        font-size: 13pt;
        font-weight: bold;
        background-color: #EEF2FF;
        border-left: 4px solid #4F46E5;
        padding: 5px 10px;
        margin-top: 15px;
        margin-bottom: 7px;
        page-break-after: avoid;
    }
    h3 {
        color: #4338CA;
        font-size: 11.2pt;
        font-weight: bold;
        border-bottom: 1px solid #E0E7FF;
        padding-bottom: 2px;
        margin-top: 12px;
        margin-bottom: 5px;
        page-break-after: avoid;
    }
    h4 {
        color: #1E293B;
        font-size: 10.4pt;
        font-weight: bold;
        margin-top: 9px;
        margin-bottom: 4px;
        page-break-after: avoid;
    }
    p {
        margin-top: 0px;
        margin-bottom: 6px;
        font-weight: 500;
        color: #1F2937;
    }
    code {
        font-family: 'Courier', monospace;
        background-color: #F1F5F9;
        color: #B91C1C;
        padding: 1px 4px;
    }
    table.clean-table {
        width: 100%;
        border-collapse: collapse;
        margin: 8px 0;
        font-size: 9.2pt;
        page-break-inside: avoid;
    }
    table.clean-table th {
        background-color: #312E81;
        color: #FFFFFF;
        font-weight: bold;
        text-align: left;
        padding: 6px 8px;
        border: 1px solid #312E81;
    }
    table.clean-table td {
        padding: 5px 8px;
        border: 1px solid #CBD5E1;
        color: #111827;
        vertical-align: top;
    }
    table.clean-table tr:nth-child(even) td {
        background-color: #F8FAFC;
    }
    .formula-box {
        background-color: #F0F9FF;
        border: 1px solid #BAE6FD;
        border-left: 4px solid #0284C7;
        padding: 7px 10px;
        color: #0C4A6E;
        font-weight: bold;
        margin: 6px 0;
        text-align: center;
        page-break-inside: avoid;
    }
    .diagram-box {
        background-color: #F8FAFC;
        border: 1px solid #CBD5E1;
        border-left: 4px solid #475569;
        padding: 8px 10px;
        color: #0F172A;
        font-family: 'Courier', monospace;
        font-size: 8.5pt;
        line-height: 1.3;
        white-space: pre-wrap;
        margin: 6px 0;
        page-break-inside: avoid;
    }
    .solved-box {
        background-color: #F0FDF4;
        border: 1px solid #BBF7D0;
        border-left: 4px solid #16A34A;
        padding: 8px 10px;
        color: #14532D;
        margin: 6px 0;
        line-height: 1.45;
        page-break-inside: avoid;
    }
    ul.primary-ul {
        margin-top: 3px;
        margin-bottom: 8px;
        padding-left: 16px;
        list-style-type: disc;
    }
    ul.nested-ul {
        margin-top: 2px;
        margin-bottom: 5px;
        padding-left: 18px;
        list-style-type: circle;
    }
    li {
        margin-bottom: 4px;
        font-weight: 500;
    }
    .detail-item {
        color: #1E3A8A;
    }
    .important-item, .important-box {
        background-color: #FEF3C7;
        border-left: 4px solid #D97706;
        padding: 5px 9px;
        color: #78350F;
        font-weight: bold;
        margin-bottom: 6px;
        page-break-inside: avoid;
    }
    #footer_content {
        text-align: right;
        font-size: 8.5pt;
        color: #4B5563;
    }
    """

    html_template = f"""
    <html>
    <head>
    <meta charset="utf-8">
    <style>
        {css_styling}
    </style>
    </head>
    <body>
        <div id="footer_content">
            Page <pdf:pagenumber /> of <pdf:pagecount /> — Cognify System Notes
        </div>
        <h1>Cognify System-Generated Lecture Notes</h1>
        {html_body}
    </body>
    </html>
    """

    pdf_buffer = io.BytesIO()
    pisa_status = pisa.CreatePDF(io.BytesIO(html_template.encode("utf-8")), dest=pdf_buffer)

    if pisa_status.err:
        return b""
    return pdf_buffer.getvalue()


def extract_text_from_pdf_bytes(pdf_bytes: bytes) -> str:
    """Extract readable text from a PDF byte stream for chatbot grounding."""
    reader = PdfReader(io.BytesIO(pdf_bytes))
    extracted_pages = []
    for page in reader.pages:
        txt = page.extract_text() or ""
        if txt.strip():
            extracted_pages.append(txt.strip())
    return "\n\n".join(extracted_pages)


# --- 4. GEMINI-FIRST CONTINUOUS ROTATION LOOP (GEMINI <-> OPENAI) ---
def call_llm_infinite_loop(prompt_text: str, gemini_key: str, openai_key: str, status_placeholder=None):
    """Prioritize Gemini first on every cycle, rotating to OpenAI only if unavailable, indefinitely."""
    attempt = 0
    while True:
        attempt += 1

        if gemini_key:
            try:
                client_gemini = genai.Client(api_key=gemini_key)
                response = client_gemini.models.generate_content(
                    model="gemini-3.5-flash-lite",
                    contents=prompt_text
                )
                if response and response.text and response.text.strip():
                    return response.text.strip(), "Google Gemini 3.5 Flash-Lite"
            except Exception:
                if status_placeholder:
                    status_placeholder.info(
                        f"🔄 Cycle {attempt}: Gemini busy/unavailable, rotating to OpenAI..."
                    )
                time.sleep(1)

        if openai_key:
            try:
                client_openai = OpenAI(api_key=openai_key)
                response = client_openai.chat.completions.create(
                    model="gpt-4o-mini",
                    messages=[{"role": "user", "content": prompt_text}]
                )
                if response and response.choices and response.choices[0].message.content:
                    return response.choices[0].message.content.strip(), "OpenAI GPT-4o-mini"
            except Exception:
                if status_placeholder:
                    status_placeholder.info(
                        f"🔄 Cycle {attempt}: OpenAI busy/unavailable, rotating back to Gemini..."
                    )
                time.sleep(1)


def verify_and_clean_notes_pass(notes_text: str, gemini_key: str, openai_key: str, status_placeholder=None) -> str:
    """
    Run a quality & accuracy verification pass on generated notes so there are no broken units,
    nonsensical lines, stray markers, or plain R1/R2 labels inside diagrams.
    """
    audit_prompt = f"""
You are a strict technical proofreader and accuracy auditor. Review the lecture notes below and fix any:
- Incorrect, contradictory, or nonsensical statements, formulas, units, or calculations.
- Plain "R1", "R2", "R3", or "RL" labels inside circuit diagrams (replace with proper circuit symbols such as zig-zag --/\\/\\-- or IEC rectangle --[===]-- for resistors, (+) and (-) for voltage sources, and directional arrows -> for current flow, while keeping algebraic symbols like R1, R2 in solved numerical steps).
- Current variable 'I' misprinted as '1' (for example, '1_1', '1_2', 'Electric Current (1)', or 't = Q / 1'), resistivity 'ρ' misprinted as 'p' or 'l', or missing units ('Ω', 'V', 'A', 'W', 'C', 'kWh').
- Stray raw markers like '===QUESTIONS_SECTION===' or raw LaTeX tokens.

Keep all accurate explanations, English or English-script Hinglish examples, tables, diagrams, solved problems, and structure intact. Output ONLY the verified, cleaned notes.

NOTES TO VERIFY:
{notes_text[:36000]}
"""
    verified_text, _ = call_llm_infinite_loop(audit_prompt, gemini_key, openai_key, status_placeholder)
    return clean_math_to_readable(verified_text)


# --- 5. SMART TRANSCRIPT CHUNKING FOR LONG LECTURES (3+ HOURS) ---
def split_transcript_into_chunks(transcript: str, max_chars: int = 28000) -> list[str]:
    """
    Split long transcripts cleanly along line boundaries using larger chunks
    to cover every topic thoroughly while keeping total note length compact and non-repetitive.
    """
    cleaned = transcript.strip()
    if len(cleaned) <= max_chars:
        return [cleaned]

    chunks = []
    current_chunk = []
    current_len = 0

    for line in cleaned.split("\n"):
        line_len = len(line) + 1
        if current_len + line_len > max_chars and current_chunk:
            chunks.append("\n".join(current_chunk))
            current_chunk = [line]
            current_len = line_len
        else:
            current_chunk.append(line)
            current_len += line_len

    if current_chunk:
        chunks.append("\n".join(current_chunk))

    return chunks


# --- 6. SIDEBAR ---
with st.sidebar:
    st.markdown(
        '<div style="font-size: 3.5rem; line-height: 1.1; margin-bottom: 8px;">🧠</div>',
        unsafe_allow_html=True
    )
    st.title("Cognify Control")
    st.write("Interface & Chatbot Language: **English**")
    st.write("Primary Generator: **Gemini**")
    st.write("Output Mode: **Direct PDF & Chatbot**")
    st.success("🟢 **Continuous Rotation Active (Gemini ↔ OpenAI)**")


# --- 7. MAIN INTERFACE (STRICTLY IN ENGLISH) ---
st.markdown('<p class="main-header">🧠 Cognify</p>', unsafe_allow_html=True)
st.markdown(
    '<p class="sub-text">Generate verified lecture note PDFs with symbolic circuit diagrams, clean formulas, aligned tables, solved problems, 20–50 questions, and a 5-minute cram sheet.</p>',
    unsafe_allow_html=True
)

mode_tab1, mode_tab2 = st.tabs([
    "📝 Single Lecture PDF Generator",
    "📚 Multi-Lecture Chapter Merger (Up to 10 Lectures)"
])

gemini_key = os.getenv("GEMINI_API_KEY")
openai_key = os.getenv("OPENAI_API_KEY")


# ==============================================================================
# TAB 1: SINGLE LECTURE PDF GENERATOR (NO ON-SCREEN NOTES RENDERING)
# ==============================================================================
with mode_tab1:
    st.markdown(
        """
        <div class="external-box" style="margin-bottom: 8px;">
            <h3>🎙️ Step 1: Transcribe Your Lecture Audio to Text</h3>
            <p style="margin-bottom: 8px;">
                To prepare your notes, first convert your lecture audio file into a text transcript using <b>EarScribe</b>:
            </p>
            <ol style="margin: 0; padding-left: 20px; line-height: 1.65;">
                <li><b>Copy the website URL</b> shown below using the copy icon on the right side of the box.</li>
                <li><b>Open a new browser tab</b>, paste the URL into the address bar, and press <b>Enter</b>.</li>
                <li><b>Upload your audio</b> on EarScribe and generate your lecture transcript.</li>
                <li><b>Return here</b>, copy the finished transcript, and paste it into <b>Step 2</b> below.</li>
            </ol>
            <p style="font-size: 0.85rem; color: #475569; margin-top: 10px; margin-bottom: 0;">
                *EarScribe is a free third-party transcription service provided for your convenience.
            </p>
        </div>
        """,
        unsafe_allow_html=True
    )
    st.code("earscribe.app", language=None)

    st.markdown("### 📝 Step 2: Paste Your Lecture Transcript")
    transcript_input = st.text_area(
        "Paste the full lecture transcript below:",
        height=220,
        placeholder="Paste your complete transcript text here..."
    )

    if not gemini_key and not openai_key:
        st.warning("⚠️ No API keys found in your `.env` file. Please configure `GEMINI_API_KEY` and/or `OPENAI_API_KEY`.")
    else:
        if st.button("✨ Generate & Verify Lecture Notes PDF"):
            if not transcript_input.strip():
                st.warning("⚠️ Please paste a lecture transcript before generating the PDF.")
            else:
                chunks = split_transcript_into_chunks(transcript_input, max_chars=28000)
                total_parts = len(chunks)
                compiled_notes_parts = []
                last_active_model = "Google Gemini 3.5 Flash-Lite"

                status_box = st.empty()

                with st.spinner(f"Generating PDF across {total_parts} balanced section(s)..."):
                    for part_idx, chunk_text in enumerate(chunks, start=1):
                        status_box.info(
                            f"📖 Processing **Part {part_idx} of {total_parts}** in backend..."
                        )

                        chunk_prompt = f"""
You are a concise, high-precision academic note-maker. You are processing **Part {part_idx} of {total_parts}** of a lecture transcript.
Cover 100% of the topics, sub-topics, laws, formulas, tables, diagrams, and solved problems in this transcript segment accurately and concisely.

CRITICAL FORMATTING & ACCURACY RULES:
1. **ZERO RAW LATEX OR SYMBOL GLITCHES**:
  - NEVER use `$`, `$$`, `\\frac`, `\\text`, `\\left`, `\\right`, `\\times`, `\\sum`, `\\mathbb`, or `\\perp`.
  - Write all equations and units cleanly using readable Unicode characters (`×`, `÷`, `=`, `²`, `³`, `∑`, `Ω`, `Δ`, `→`, `∝`, `ρ`, `V`, `A`, `W`, `C`, `kWh`, parentheses, and forward slashes).
  - Always use `I` (not `1`) for current and current subscripts like `I_1`, `I_2`, `I_total`.
  - Put key equations on a single standalone line starting with `Formula: `.

2. **SYMBOLIC CIRCUIT DIAGRAMS (NO PLAIN R1/R2 IN DIAGRAMS)**:
- Include clean symbolic diagrams inside fenced blocks (``` ... ```) for key circuit topics (such as series circuits, parallel circuits, voltage dividers, current dividers, and Thevenin equivalent circuits).
  - Inside diagram blocks, represent resistors using proper circuit symbols (`--/\\/\\--` or `--[===]--`), voltage sources with `( + )` / `( - )` or battery plates `| |`, and current paths with `->` arrows—do NOT use plain `R1`, `R2`, `R3`, or `RL` text labels inside diagrams.
  - Using `R1`, `R2`, etc. as algebraic variables inside solved numerical steps is fine.

3. **PROPER MARKDOWN TABLES FOR COMPARISONS & SUMMARIES**:
- Use clean Markdown pipe tables (`| Col 1 | Col 2 |`) for comparisons and summaries.

4. **CONSISTENT SOLVED NUMERICAL FORMAT**:
- Format every solved numerical consistently:
     Solved Question: [Problem statement]
- Given: [Values with units]
- Formula: [Formula]
- Steps: [Clear steps]
- Final Answer: [Answer with unit]

5. **CLEAR HIERARCHY, MEANINGS, EXAMPLES & HIGHLIGHTS**:
- Use `## Main Topic Heading`, `### Sub-Heading`, and `#### Breakdown` with concise overviews and focused bullets.
  - Use `- **Meaning:** ...`, `- **Example:** ...` (in English if spoken in English; in **Hinglish using English Latin letters only** if spoken in Hindi, never Devanagari), and `- ⭐ [IMPORTANT]: ...`.

Output ONLY the structured notes for Part {part_idx} of {total_parts}:

LECTURE TRANSCRIPT SEGMENT ({part_idx}/{total_parts}):
{chunk_text}
"""
                        part_notes, last_active_model = call_llm_infinite_loop(
                            chunk_prompt, gemini_key, openai_key, status_box
                        )
                        compiled_notes_parts.append(part_notes.strip())

                    status_box.info("🔍 Verifying accuracy, units, and diagram symbols before building PDF...")
                    raw_merged_notes = "\n\n---\n\n".join(compiled_notes_parts)
                    verified_notes = verify_and_clean_notes_pass(
                        raw_merged_notes, gemini_key, openai_key, status_box
                    )

                    status_box.info(
                        "❓ Generating 20–50 unique practice questions and a compact 5-Minute Exam Cram Sheet..."
                    )

                    notes_for_qa = verified_notes[:36000]
                    qa_cram_prompt = f"""
You are an expert academic examiner. Based strictly on the lecture notes below, generate:
1. A **Unique Practice Question Bank** with **between 20 and 50 unique, concise Q&A pairs** with direct answers and exact units.
2. A **5-Minute Exam Cram Sheet** containing compact formulas, key rules, and essential takeaways.

CRITICAL RULE:
- NEVER use raw LaTeX commands (`$`, `$$`, `\\frac`, `\\text`, `\\times`, `\\sum`, `\\mathbb`) or section markers like `===QUESTIONS_SECTION===`.
- Write clean readable math (`×`, `÷`, `²`, `∑`, `Ω`, `V`, `A`, `W`, `/`) and use `I` (not `1`) for current.

Separate the two sections using the exact delimiter `===CRAM_SHEET===`:

(Write 20 to 50 unique numbered Q&A items.)

===CRAM_SHEET===
(Write the concise 5-Minute Exam Cram Sheet.)

LECTURE NOTES:
{notes_for_qa}
"""
                    qa_cram_raw, _ = call_llm_infinite_loop(
                        qa_cram_prompt, gemini_key, openai_key, status_box
                    )

                questions_part = ""
                cram_part = ""

                if "===CRAM_SHEET===" in qa_cram_raw:
                    q_raw, c_raw = qa_cram_raw.split("===CRAM_SHEET===", 1)
                    questions_part = re.sub(r"={2,}\s*QUESTIONS_SECTION\s*={2,}", "", q_raw).strip()
                    cram_part = re.sub(r"={2,}\s*CRAM_SHEET\s*={2,}", "", c_raw).strip()
                else:
                    questions_part = re.sub(r"={2,}\s*QUESTIONS_SECTION\s*={2,}", "", qa_cram_raw).strip()
                    cram_part = "## Key Formulas & Laws\n- Review the lecture notes above."

                clean_notes = clean_math_to_readable(verified_notes)
                clean_questions = clean_math_to_readable(questions_part)
                clean_cram = clean_math_to_readable(cram_part)

                pdf_bytes = build_system_pdf(clean_notes, clean_questions, clean_cram)

                status_box.empty()

                # Store backend knowledge for chatbot without rendering notes on screen
                st.session_state["generated_pdf_bytes"] = pdf_bytes
                st.session_state["transcript_knowledge_bundle"] = (
                    f"LECTURE NOTES:\n{clean_notes[:35000]}\n\n"
                    f"QUESTIONS:\n{clean_questions[:10000]}\n\n"
                    f"CRAM SHEET:\n{clean_cram}"
                )
                st.session_state["has_transcript_notes"] = True
                st.session_state["chat_history"] = []

                st.success(
                    f"✅ Verified PDF generated in backend via **{last_active_model}**! Download below and use the chatbot anytime."
                )

        if st.session_state.get("generated_pdf_bytes"):
            st.markdown("---")
            st.subheader("📥 Download Verified Lecture Notes PDF")
            st.download_button(
                label="📥 Download Complete Lecture Notes PDF",
                data=st.session_state["generated_pdf_bytes"],
                file_name="Cognify_Complete_Lecture_Notes.pdf",
                mime="application/pdf"
            )

        # --- CHATBOT SECTION (USES TRANSCRIPT NOTES WHEN GENERATED, OR DIRECT PDF UPLOAD BUTTON WHEN NOT) ---
        st.markdown("---")
        st.subheader("💬 Lecture Tutor Chatbot (English Only)")

        active_knowledge_text = ""
        source_label = ""

        if st.session_state.get("has_transcript_notes") and st.session_state.get("transcript_knowledge_bundle"):
            active_knowledge_text = st.session_state["transcript_knowledge_bundle"]
            source_label = "Generated Lecture Notes (from your transcript)"
        else:
            st.info(
                "No transcript notes generated in this session yet. Upload a notes PDF below to ask questions directly from it."
            )
            uploaded_chat_pdf = st.file_uploader(
                "📎 Upload Notes PDF to Chat Directly",
                type=["pdf"],
                key="chatbot_direct_pdf_uploader"
            )
            if uploaded_chat_pdf is not None:
                try:
                    extracted_pdf_text = extract_text_from_pdf_bytes(uploaded_chat_pdf.read())
                    if extracted_pdf_text.strip():
                        st.session_state["uploaded_pdf_knowledge"] = extracted_pdf_text[:45000]
                        st.session_state["uploaded_pdf_name"] = uploaded_chat_pdf.name
                    else:
                        st.warning("⚠️ Could not extract readable text from this PDF.")
                except Exception as exc:
                    st.error(f"⚠️ Error reading uploaded PDF: {exc}")

            if st.session_state.get("uploaded_pdf_knowledge"):
                active_knowledge_text = st.session_state["uploaded_pdf_knowledge"]
                source_label = f"Uploaded PDF: {st.session_state.get('uploaded_pdf_name', 'Notes PDF')}"

        if source_label:
            st.caption(f"Active Chatbot Knowledge Source: **{source_label}**")

        for msg in st.session_state.get("chat_history", []):
            with st.chat_message(msg["role"]):
                st.markdown(msg["content"])

        user_q = st.chat_input("Ask a question about your lecture notes or uploaded PDF...")
        if user_q:
            st.session_state.setdefault("chat_history", []).append({"role": "user", "content": user_q})
            with st.chat_message("user"):
                st.markdown(user_q)

            with st.chat_message("assistant"):
                if not active_knowledge_text.strip():
                    reply_text = (
                        "Please generate notes from a lecture transcript above or upload a notes PDF first so I can answer from your study material."
                    )
                else:
                    chat_status = st.empty()
                    try:
                        with st.spinner("Generating answer in English..."):
                            tutor_prompt = f"""
You are a helpful academic tutor. Answer the student's question strictly using the study material below.
Always reply strictly in clear, natural English. Never output raw LaTeX syntax—use clean readable math symbols.

STUDY MATERIAL:
{active_knowledge_text}

STUDENT QUESTION:
{user_q}
"""
                            reply_text, _ = call_llm_infinite_loop(
                                tutor_prompt, gemini_key, openai_key, chat_status
                            )
                            reply_text = clean_math_to_readable(reply_text)
                    except Exception as exc:
                        reply_text = f"Sorry, I could not generate an answer right now due to a service error: {exc}"
                    finally:
                        chat_status.empty()

                st.markdown(reply_text)
                st.session_state["chat_history"].append({"role": "assistant", "content": reply_text})


# ==============================================================================
# TAB 2: MULTI-LECTURE CHAPTER MERGER (UP TO 10 LECTURES)
# ==============================================================================
with mode_tab2:
    st.subheader("📚 Combine Up to 10 Same-Chapter Lecture PDFs in Learning Order")
    st.write(
        "Upload up to **10 lecture PDFs** from the same chapter. "
        "The system determines the logical study order based on topic prerequisites and continuations across lectures, "
        "and merges each lecture cleanly in order."
    )

    uploaded_files = st.file_uploader(
        "Upload up to 10 PDF lecture files:",
        type=["pdf"],
        accept_multiple_files=True
    )

    if uploaded_files:
        if len(uploaded_files) > 10:
            st.error("⚠️ Please upload at most 10 PDF files at a time.")
        elif not gemini_key and not openai_key:
            st.warning("⚠️ No API keys found in your `.env` file.")
        else:
            st.info(f"📄 {len(uploaded_files)} PDF files selected.")
            if st.button("🔗 Order Lectures & Merge PDF"):
                summaries = []
                pdf_store = {}
                merge_status = st.empty()

                try:
                    for idx, f in enumerate(uploaded_files):
                        data = f.read()
                        pdf_store[idx] = {"name": f.name, "bytes": data}
                        reader = PdfReader(io.BytesIO(data))
                        page_count = len(reader.pages)
                        start_txt = (reader.pages[0].extract_text() or "")[:900] if page_count > 0 else ""
                        end_txt = (reader.pages[-1].extract_text() or "")[-900:] if page_count > 0 else ""
                        mid_preview = "\n".join(
                            [(p.extract_text() or "")[:400] for p in reader.pages[:6]]
                        )
                        summaries.append(
                            f"Index: {idx} | File: {f.name} | Pages: {page_count}\n"
                            f"Start: {start_txt}\n"
                            f"Preview: {mid_preview[:1400]}\n"
                            f"End: {end_txt}\n---\n"
                        )

                    order_prompt = f"""
You are a curriculum sequencing assistant. Analyze these {len(uploaded_files)} lecture PDFs from the same chapter.
Determine the logical learning order (foundational topics first, followed by dependent or continuing topics).
Do not alter or split individual lectures; keep each lecture's pages together in sequence.

Respond ONLY with valid JSON in this exact format:
{{
  "ordered_indices": [0, 1],
  "reasons": ["Reason for step 1", "Reason for step 2"]
}}

LECTURE SUMMARIES:
{''.join(summaries)}
"""
                    with st.spinner("Determining systematic lecture order..."):
                        order_raw, model_used = call_llm_infinite_loop(
                            order_prompt, gemini_key, openai_key, merge_status
                        )
                    merge_status.empty()

                    try:
                        cleaned_json = order_raw.strip()
                        if "```" in cleaned_json:
                            cleaned_json = cleaned_json.split("```")[1]
                            if cleaned_json.startswith("json"):
                                cleaned_json = cleaned_json[4:]
                        parsed = json.loads(cleaned_json.strip())
                        raw_indices = parsed.get("ordered_indices", list(range(len(uploaded_files))))
                        reasons = parsed.get("reasons", [])
                    except Exception:
                        raw_indices = list(range(len(uploaded_files)))
                        reasons = ["Ordered as uploaded."]

                    seen = set()
                    final_indices = []
                    for i in raw_indices:
                        if isinstance(i, int) and 0 <= i < len(uploaded_files) and i not in seen:
                            final_indices.append(i)
                            seen.add(i)
                    for i in range(len(uploaded_files)):
                        if i not in seen:
                            final_indices.append(i)

                    writer = PdfWriter()
                    for idx in final_indices:
                        r = PdfReader(io.BytesIO(pdf_store[idx]["bytes"]))
                        for page in r.pages:
                            writer.add_page(page)

                    out_buf = io.BytesIO()
                    writer.write(out_buf)
                    merged_bytes = out_buf.getvalue()

                    st.success(f"✅ Merged {len(final_indices)} lectures in order using **{model_used}**.")
                    for pos, file_idx in enumerate(final_indices, start=1):
                        r_text = reasons[pos - 1] if pos - 1 < len(reasons) else ""
                        st.write(f"**{pos}.** `{pdf_store[file_idx]['name']}` — {r_text}")

                    st.download_button(
                        label="📥 Download Merged Chapter PDF",
                        data=merged_bytes,
                        file_name="Cognify_Merged_Chapter_Notes.pdf",
                        mime="application/pdf"
                    )
                except Exception as exc:
                    merge_status.empty()
                    st.error(f"⚠️ Merge failed due to an error: {exc}")
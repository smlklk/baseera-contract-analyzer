import json
import os
import sqlite3
import time
from datetime import datetime
import pandas as pd
import streamlit as st
from google import genai
from google.genai import types
from pypdf import PdfReader

st.set_page_config(
    page_title="بصيرة — فحص العقود والشروط",
    page_icon="🛡️",
    layout="wide",
    initial_sidebar_state="expanded",
)

try:
    API_KEY = st.secrets["API_KEY"]
except Exception:
    API_KEY = os.getenv("API_KEY", "")
client = genai.Client(api_key=API_KEY)
DB_FILE = "baseera_history.db"
ACTIVE_MODEL = "gemini-3.5-flash-lite"

SAMPLES = {
    "عقد اشتراك رقمي (فخاخ ورسوم)": (
        "شروط استخدام منصة رفيق السحابية",
        """شروط وأحكام خدمة "رفيق المهام السحابية"
1. يبدأ الاشتراك المجاني لمدة 7 أيام، وبعد انتهائها يتحول الحساب تلقائياً إلى اشتراك مدفوع بقيمة 149 ريالاً شهرياً ما لم يتم الإلغاء قبل نهاية الفترة التجريبية بـ 48 ساعة على الأقل.
2. يحق لمقدم الخدمة تعديل الباقات أو إضافة رسوم تشغيل إضافية في أي وقت، ويُعد استمرار استخدام الحساب موافقة نهائية على الأسعار الجديدة.
3. لا يمكن استرداد قيمة الاشتراك بعد خصم الدفعة الشهرية، وفي حال إلغاء الباقة السنوية قبل إتمام مدتها تُحتسب رسوم إنهاء بقيمة شهرين إضافيين.
4. يمنح المستخدم الخدمة صلاحية تحليل الملفات والمحادثات المرفوعة ومشاركة البيانات الإحصائية وسلوك الاستخدام مع جهات خارجية لأغراض التحسين والتسويق.
5. تُخلي الخدمة مسؤوليتها عن أي توقف مؤقت أو فقدان للملفات، ويوافق المستخدم على حصر تسوية النزاعات في جهة تحكيم يحددها مقدم الخدمة.""",
    ),
    "اتفاقية باللغة الإنجليزية (AR ← EN)": (
        "CloudSync SaaS Terms (English)",
        """CloudSync Enterprise Terms of Service
1. Automatic Renewal: Your annual subscription ($1,200/year) automatically renews for successive 12-month periods unless canceled in writing at least 60 days prior to the renewal date.
2. Data Licensing: By uploading documents to the platform, you grant CloudSync a worldwide, perpetual, royalty-free license to process, analyze, and share anonymized usage patterns with third-party partners.
3. Unilateral Modification: We reserve the right to modify pricing and service limits at our sole discretion with 7 days' notice posted on our website.
4. Limitation of Liability: In no event shall CloudSync's total liability exceed $50 USD, regardless of data loss or business interruption.""",
    ),
    "نص عادي غير ملزم (اختبار الذكاء)": (
        "مقال تعريفي عام (غير تعاقدي)",
        """تقرير حول تطور أدوات الإنتاجية الرقمية
شهدت تطبيقات إدارة المهام وتنظيم العمل تطوراً ملحوظاً خلال السنوات الأخيرة، حيث أصبحت الفرق تعتمد على الحوسبة السحابية لمشاركة الملفات ومتابعة المشاريع عن بُعد.
يساعد تنظيم الوقت وتقسيم المهام اليومية على رفع كفاءة الإنجاز وتقليل التشتت أثناء العمل الدراسي أو المهني.
هذا النص مجرد عرض معلوماتي عام ولا يتضمن أي التزامات مالية أو تعاقدية أو شروط استخدام ملزمة.""",
    ),
}

def init_db():
    conn = sqlite3.connect(DB_FILE)
    c = conn.cursor()
    c.execute(
        """
        CREATE TABLE IF NOT EXISTS scans (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            title TEXT,
            doc_type TEXT,
            risk_score INTEGER,
            verdict TEXT,
            has_binding INTEGER,
            created_at TEXT,
            user_notes TEXT,
            raw_text TEXT,
            numbered_text TEXT,
            result_json TEXT
        )
        """
    )
    conn.commit()
    conn.close()


def save_scan(title: str, data: dict, raw_text: str, numbered_text: str, user_notes: str = ""):
    conn = sqlite3.connect(DB_FILE)
    c = conn.cursor()
    c.execute(
        """
        INSERT INTO scans (title, doc_type, risk_score, verdict, has_binding, created_at, user_notes, raw_text, numbered_text, result_json)
        VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        """,
        (
            title,
            data.get("document_type", "غير محدد"),
            int(data.get("risk_score", 0)),
            data.get("decision_verdict", "يحتاج مراجعة"),
            1 if data.get("has_binding_clauses") else 0,
            datetime.now().strftime("%Y-%m-%d %H:%M"),
            user_notes,
            raw_text,
            numbered_text,
            json.dumps(data, ensure_ascii=False),
        ),
    )
    conn.commit()
    conn.close()


def update_scan_notes(scan_id: int, notes: str):
    conn = sqlite3.connect(DB_FILE)
    c = conn.cursor()
    c.execute("UPDATE scans SET user_notes = ? WHERE id = ?", (notes, scan_id))
    conn.commit()
    conn.close()


def get_all_scans():
    conn = sqlite3.connect(DB_FILE)
    c = conn.cursor()
    c.execute("SELECT id, title, doc_type, risk_score, verdict, created_at FROM scans ORDER BY id DESC")
    rows = c.fetchall()
    conn.close()
    return rows


def get_scan_by_id(scan_id: int):
    conn = sqlite3.connect(DB_FILE)
    c = conn.cursor()
    c.execute(
        "SELECT id, title, user_notes, raw_text, numbered_text, result_json, created_at FROM scans WHERE id = ?",
        (scan_id,),
    )
    row = c.fetchone()
    conn.close()
    return row


def delete_scan(scan_id: int):
    conn = sqlite3.connect(DB_FILE)
    c = conn.cursor()
    c.execute("DELETE FROM scans WHERE id = ?", (scan_id,))
    conn.commit()
    conn.close()


init_db()

st.markdown(
    """
    <style>
    @import url('https://fonts.googleapis.com/css2?family=IBM+Plex+Sans+Arabic:wght@400;500;600;700&display=swap');

    html, body, [class*="css"] {
        font-family: 'IBM Plex Sans Arabic', sans-serif;
    }

    #MainMenu, footer {visibility: hidden;}
    header[data-testid="stHeader"] {background: transparent;}

    .stApp,
    [data-testid="stAppViewContainer"],
    [data-testid="stMain"],
    .block-container,
    [data-testid="stMarkdownContainer"],
    [data-testid="stText"],
    [data-testid="stHeading"],
    .stAlert {
        direction: rtl !important;
        text-align: right !important;
    }

    .stApp {
        background-color: #0b0e14;
    }

    [data-testid="stSidebar"] {
        background-color: #111622;
        border-left: 1px solid #1e2638;
        direction: rtl !important;
        text-align: right !important;
    }

    [data-testid="stSidebar"] * {
        direction: rtl !important;
        text-align: right !important;
    }

    textarea,
    input[type="text"],
    .stTextArea textarea,
    .stTextInput input {
        direction: rtl !important;
        text-align: right !important;
    }

    [data-testid="stCheckbox"] {
        direction: rtl !important;
        text-align: right !important;
        justify-content: flex-start !important;
    }

    [data-testid="stCheckbox"] label {
        direction: rtl !important;
        text-align: right !important;
        width: 100%;
    }

    .bs-masthead {
        display: flex;
        justify-content: space-between;
        align-items: center;
        background: linear-gradient(135deg, #131a29 0%, #0f1522 100%);
        border: 1px solid #253147;
        border-right: 5px solid #3b82f6;
        border-radius: 10px;
        padding: 18px 24px;
        margin-bottom: 16px;
        direction: rtl !important;
        text-align: right !important;
    }

    .bs-brand-title {
        font-size: 1.65rem;
        font-weight: 700;
        color: #f8fafc;
        margin: 0;
        text-align: right !important;
    }

    .bs-brand-sub {
        font-size: 0.92rem;
        color: #94a3b8;
        margin: 4px 0 0 0;
        text-align: right !important;
    }

    .bs-badges {
        display: flex;
        gap: 8px;
        flex-wrap: wrap;
    }

    .bs-pill {
        background: #1a2336;
        border: 1px solid #2e3e5c;
        color: #93c5fd;
        padding: 6px 12px;
        border-radius: 6px;
        font-size: 0.8rem;
        font-weight: 600;
    }

    .bs-section-title {
        font-size: 1.08rem;
        font-weight: 700;
        color: #f1f5f9;
        margin: 8px 0 10px 0;
        text-align: right !important;
        direction: rtl !important;
    }

    .bs-stat {
        background: #131926;
        border: 1px solid #232d42;
        border-radius: 8px;
        padding: 14px 16px;
        direction: rtl !important;
        text-align: right !important;
    }

    .bs-stat-k {
        font-size: 0.8rem;
        color: #94a3b8;
        margin-bottom: 4px;
        text-align: right !important;
    }

    .bs-stat-v {
        font-size: 1.3rem;
        font-weight: 700;
        color: #f1f5f9;
        text-align: right !important;
    }

    .bs-card {
        background: #131926;
        border: 1px solid #232d42;
        border-radius: 8px;
        padding: 14px 16px;
        margin-bottom: 10px;
        direction: rtl !important;
        text-align: right !important;
    }

    .bs-quote {
        background: #0c1018;
        border-right: 3px solid #3b82f6;
        padding: 10px 12px;
        border-radius: 4px;
        color: #e2e8f0;
        margin-bottom: 8px;
        font-size: 0.92rem;
        direction: rtl !important;
        text-align: right !important;
    }

    .bs-trap {
        background: #1a1216;
        border: 1px solid #3d2129;
        border-right: 4px solid #ef4444;
        border-radius: 8px;
        padding: 12px 14px;
        margin-bottom: 10px;
        color: #f8fafc;
        direction: rtl !important;
        text-align: right !important;
    }

    .bs-scenario {
        background: #19160f;
        border: 1px solid #3d331a;
        border-right: 4px solid #eab308;
        border-radius: 8px;
        padding: 14px 16px;
        color: #fef9c3;
        line-height: 1.75;
        direction: rtl !important;
        text-align: right !important;
    }

    .bs-q {
        background: #101a17;
        border: 1px solid #1e3830;
        border-right: 4px solid #10b981;
        border-radius: 8px;
        padding: 11px 14px;
        margin-bottom: 8px;
        color: #d1fae5;
        direction: rtl !important;
        text-align: right !important;
    }
    </style>
    """,
    unsafe_allow_html=True,
)


def add_line_numbers(text: str) -> str:
    lines = [line.strip() for line in text.splitlines() if line.strip()]
    return "\n".join([f"[سطر {i + 1}] {line}" for i, line in enumerate(lines)])


def render_horizontal_bars(counts: dict, heading: str):
    st.markdown(f'<div class="bs-section-title">{heading}</div>', unsafe_allow_html=True)
    if not counts:
        st.caption("لا توجد بيانات متاحة للعرض.")
        return
    total = sum(counts.values()) or 1
    for label, count in counts.items():
        pct = int((count / total) * 100)
        c_lbl, c_prog, c_val = st.columns([2.4, 5.4, 1.2])
        with c_lbl:
            st.markdown(f'<div style="text-align:right;direction:rtl;">{label}</div>', unsafe_allow_html=True)
        with c_prog:
            st.progress(min(max(count / total, 0.0), 1.0))
        with c_val:
            st.markdown(f'<div style="text-align:right;direction:rtl;color:#94a3b8;font-size:0.85rem;">{count} ({pct}%)</div>', unsafe_allow_html=True)


def build_negotiation_letter(title: str, data: dict) -> str:
    questions = data.get("negotiation_questions", [])
    q_lines = "\n".join([f"{i}. {q}" for i, q in enumerate(questions, 1)])
    return f"""الموضوع: طلب إيضاح وتعديل بنود قبل القبول — ({title})

السلام عليكم ورحمة الله وبركاته،

إشارة إلى الشروط والأحكام أو العقد المعروض، نرجو توضيح أو مراجعة النقاط التالية قبل اعتماد الموافقة:

{q_lines}

شاكرين تعاونكم، وبانتظار إفادتكم."""


def analyze_with_fallback(numbered_text: str, system_prompt: str) -> dict:
    if not API_KEY:
        raise RuntimeError("مفتاح API غير مضبوط. أضف API_KEY في إعدادات Secrets أو متغيرات البيئة.")
    last_err = None
    for _ in range(3):
        try:
            resp = client.models.generate_content(
                model=ACTIVE_MODEL,
                contents=numbered_text,
                config=types.GenerateContentConfig(
                    system_instruction=system_prompt,
                    response_mime_type="application/json",
                    temperature=0.2,
                ),
            )
            if resp and resp.text:
                return json.loads(resp.text)
        except Exception as err:
            last_err = err
            if "503" in str(err) or "UNAVAILABLE" in str(err):
                time.sleep(1.5)
                continue
            break
    raise RuntimeError(f"تعذر إتمام الفحص عبر {ACTIVE_MODEL}: {last_err}")


SYSTEM_PROMPT = """
أنت «بصيرة»، أداة متخصصة في فحص العقود والشروط والأحكام وكشف المخاطر والفخاخ النصية باللغة العربية أو الإنجليزية.
قد يصلك النص باللغة العربية أو الإنجليزية أو مزيج بينهما، ويكون مرقّماً بالأسطر بصيغة [سطر X].
يجب أن تكون جميع مخرجاتك النصية (التلخيص، التصنيفات، الشرح، الفخاخ، السيناريو، أسئلة التفاوض) باللغة العربية الفصيحة الواضحة والمباشرة، مع الإبقاء على الاقتباس الأصلي كما ورد في النص (quote).

أرجع النتيجة بصيغة JSON صالحة فقط تطابق هذا الهيكل تماماً:
{
  "document_type": "عقد أو شروط وأحكام أو اتفاقية أو نص غير تعاقدي",
  "has_binding_clauses": true,
  "risk_score": 80,
  "decision_verdict": "مناسب بعد المراجعة أو يحتاج تفاوض قبل القبول أو مرتفع الخطورة — حذر",
  "quick_summary": "ملخص مباشر باللغة العربية يوضح جوهر النص والالتزامات الرئيسية",
  "what_if_scenario": "توضيح عملي باللغة العربية لما قد يترتب على المستخدم لو وافق على النص كما هو",
  "key_highlights": ["نقطة بارزة 1", "نقطة بارزة 2"],
  "hidden_traps": [
    {
      "line_number": "سطر 5",
      "trap_title": "عنوان مختصر للفخ أو الصياغة الملتبسة",
      "detail": "شرح واضح باللغة العربية لسبب خطورة هذه الصياغة"
    }
  ],
  "clauses": [
    {
      "line_number": "سطر 2",
      "category": "مالي أو خصوصية وبيانات أو تجديد عقود أو حقوق والتزامات",
      "risk_level": "مرتفع أو متوسط أو منخفض",
      "quote": "النص الأصلي كما ورد (عربي أو إنجليزي)",
      "explanation": "شرح مبسط وواضح باللغة العربية لبند المخاطرة أو الالتزام"
    }
  ],
  "negotiation_questions": ["سؤال تفاوض واضح باللغة العربية 1", "سؤال تفاوض 2"]
}

القواعد:
0. حدد نوع النص وتحقق هل يحتوي على بنود أو التزامات ملزمة (has_binding_clauses). إذا لم يكن نصاً تعاقدياً ملزماً، اجعل has_binding_clauses = false، و risk_score = 0، و clauses = []، و hidden_traps = []، و negotiation_questions = []، ووضّح ذلك في quick_summary.
1. عند وجود بنود ملزمة (true)، استخرج البنود المرتبطة بالرسوم الخفية، التجديد التلقائي، الخصوصية ومشاركة البيانات، أو التزامات وحقوق الطرفين مع رقم السطر والاقتباس الحرفي وشرح عربي واضح حتى لو كان النص الأصلي بالإنجليزية.
2. اجعل الشرح والأسئلة مباشرة وعملية دون حشو.
"""

if "active_view" not in st.session_state:
    st.session_state.active_view = "الفحص"
if "current_scan_id" not in st.session_state:
    st.session_state.current_scan_id = None
if "current_data" not in st.session_state:
    st.session_state.current_data = None
if "current_numbered" not in st.session_state:
    st.session_state.current_numbered = ""
if "current_title" not in st.session_state:
    st.session_state.current_title = "مستند جديد"
if "current_notes" not in st.session_state:
    st.session_state.current_notes = ""
if "input_buffer" not in st.session_state:
    st.session_state.input_buffer = ""

with st.sidebar:
    st.markdown('<div class="bs-section-title">سجل الفحوصات</div>', unsafe_allow_html=True)
    scans_list = get_all_scans()
    st.caption(f"عدد المستندات المحفوظة: {len(scans_list)}")

    if scans_list:
        for scan_id, s_title, s_type, s_score, s_verdict, s_date in scans_list:
            lvl_tag = "مرتفع" if s_score >= 70 else ("متوسط" if s_score >= 35 else "منخفض")
            c_open, c_del = st.columns([4.2, 1])
            with c_open:
                if st.button(f"{s_title} ({s_score}% · {lvl_tag})", key=f"open_{scan_id}", use_container_width=True):
                    row = get_scan_by_id(scan_id)
                    if row:
                        st.session_state.current_scan_id = row[0]
                        st.session_state.current_title = row[1]
                        st.session_state.current_notes = row[2] or ""
                        st.session_state.input_buffer = row[3]
                        st.session_state.current_numbered = row[4]
                        st.session_state.current_data = json.loads(row[5])
                        st.session_state.active_view = "الفحص"
                        st.rerun()
            with c_del:
                if st.button("حذف", key=f"del_{scan_id}", help="حذف السجل"):
                    delete_scan(scan_id)
                    if st.session_state.current_scan_id == scan_id:
                        st.session_state.current_scan_id = None
                        st.session_state.current_data = None
                    st.rerun()
    else:
        st.caption("لا توجد فحوصات محفوظة بعد. اختر إحدى العينات الجاهزة للبدء.")

st.markdown(
    """
    <div class="bs-masthead">
        <div>
            <div class="bs-brand-title">بصيرة — فاحص العقود والشروط</div>
            <div class="bs-brand-sub">تحليل العقود والشروط (عربي / إنجليزي)، ربط البنود بأرقام الأسطر، كشف الفخاخ، وصياغة التفاوض</div>
        </div>
        <div class="bs-badges">
            <span class="bs-pill">AR / EN ← عربي</span>
        </div>
    </div>
    """,
    unsafe_allow_html=True,
)

nav_items = ["الفحص", "الفخاخ والسيناريو", "الإحصائيات", "المقارنة", "التفاوض والملاحظات"]
nav_cols = st.columns(len(nav_items))
for idx, label in enumerate(nav_items):
    with nav_cols[idx]:
        is_active = st.session_state.active_view == label
        if st.button(
            label,
            key=f"nav_{label}",
            type="primary" if is_active else "secondary",
            use_container_width=True,
        ):
            st.session_state.active_view = label
            st.rerun()

st.markdown("")
view = st.session_state.active_view

if view == "الفحص":
    st.markdown('<div class="bs-section-title">تجربة سريعة بنقرة واحدة</div>', unsafe_allow_html=True)
    s_cols = st.columns(len(SAMPLES))
    for i, (btn_label, (s_title, s_body)) in enumerate(SAMPLES.items()):
        with s_cols[i]:
            if st.button(btn_label, key=f"sample_{i}", use_container_width=True):
                st.session_state.current_title = s_title
                st.session_state.input_buffer = s_body
                st.session_state.current_data = None
                st.rerun()

    col_title, col_mode = st.columns([1.5, 1.5])
    with col_title:
        doc_title = st.text_input("عنوان المستند", value=st.session_state.current_title)
    with col_mode:
        input_mode = st.radio("مصدر النص", ["لصق نص (عربي أو إنجليزي)", "رفع ملف PDF"], horizontal=True)

    raw_text = ""
    if input_mode == "لصق نص (عربي أو إنجليزي)":
        raw_text = st.text_area(
            "نص الاتفاقية أو الشروط",
            value=st.session_state.input_buffer,
            height=175,
            placeholder="الصق نص العقد أو الشروط هنا بالعربية أو الإنجليزية، أو اختر عينة جاهزة بالأعلى...",
        )
        st.session_state.input_buffer = raw_text
    else:
        pdf_file = st.file_uploader("رفع ملف PDF", type=["pdf"])
        if pdf_file:
            reader = PdfReader(pdf_file)
            raw_text = "\n".join([p.extract_text() or "" for p in reader.pages])
            st.session_state.input_buffer = raw_text
            if doc_title == "مستند جديد":
                doc_title = pdf_file.name
            st.success(f"تم استخراج النص من {len(reader.pages)} صفحة.")

    b_run, b_reset, _ = st.columns([1.4, 0.9, 2.7])
    with b_run:
        run_clicked = st.button("بدء الفحص والحفظ", type="primary", use_container_width=True)
    with b_reset:
        if st.button("تفريغ", use_container_width=True):
            st.session_state.current_scan_id = None
            st.session_state.current_data = None
            st.session_state.current_numbered = ""
            st.session_state.current_title = "مستند جديد"
            st.session_state.current_notes = ""
            st.session_state.input_buffer = ""
            st.rerun()

    if run_clicked:
        if not raw_text.strip():
            st.warning("يرجى إدخال نص أو رفع ملف PDF أولاً.")
        else:
            numbered_text = add_line_numbers(raw_text)
            with st.spinner("جاري تحليل النص واستخراج المخاطر..."):
                try:
                    parsed = analyze_with_fallback(numbered_text, SYSTEM_PROMPT)
                    final_title = doc_title.strip() or f"مستند {datetime.now().strftime('%H:%M')}"
                    save_scan(final_title, parsed, raw_text, numbered_text, st.session_state.current_notes)
                    latest = get_all_scans()
                    st.session_state.current_scan_id = latest[0][0] if latest else None
                    st.session_state.current_data = parsed
                    st.session_state.current_numbered = numbered_text
                    st.session_state.current_title = final_title
                    st.toast("تم حفظ الفحص في السجل.")
                except Exception as e:
                    st.error(str(e))

    data = st.session_state.current_data
    numbered_text = st.session_state.current_numbered

    if data:
        st.divider()
        score = int(data.get("risk_score", 0))
        clauses = data.get("clauses", [])
        traps = data.get("hidden_traps", [])
        score_color = "#ef4444" if score >= 70 else ("#f59e0b" if score >= 35 else "#22c55e")

        m1, m2, m3, m4 = st.columns(4)
        with m1:
            st.markdown(
                f'<div class="bs-stat"><div class="bs-stat-k">نوع المستند</div><div class="bs-stat-v">{data.get("document_type", "-")}</div></div>',
                unsafe_allow_html=True,
            )
        with m2:
            st.markdown(
                f'<div class="bs-stat"><div class="bs-stat-k">مؤشر الخطورة</div><div class="bs-stat-v" style="color:{score_color};">{score} / 100</div></div>',
                unsafe_allow_html=True,
            )
        with m3:
            st.markdown(
                f'<div class="bs-stat"><div class="bs-stat-k">البنود المرصودة</div><div class="bs-stat-v">{len(clauses)}</div></div>',
                unsafe_allow_html=True,
            )
        with m4:
            st.markdown(
                f'<div class="bs-stat"><div class="bs-stat-k">الفخاخ النصية</div><div class="bs-stat-v">{len(traps)}</div></div>',
                unsafe_allow_html=True,
            )

        st.markdown("")
        st.info(f"**التوصية:** {data.get('decision_verdict', '-')} — {data.get('quick_summary', '')}")

        if data.get("has_binding_clauses") and clauses:
            left_pane, right_pane = st.columns([1, 1.2], gap="large")
            with left_pane:
                st.markdown('<div class="bs-section-title">النص المرجعي المرقّم</div>', unsafe_allow_html=True)
                st.text_area("النص المرقّم", value=numbered_text, height=470, disabled=True, label_visibility="collapsed")
            with right_pane:
                st.markdown('<div class="bs-section-title">البنود والشرح بالعربية</div>', unsafe_allow_html=True)
                lvl_filter = st.selectbox("تصفية حسب مستوى الخطورة", ["الكل", "مرتفع", "متوسط", "منخفض"])
                for item in clauses:
                    lvl = item.get("risk_level", "متوسط")
                    if lvl_filter != "الكل" and lvl != lvl_filter:
                        continue
                    with st.expander(f"{item.get('category', 'بند')} — {item.get('line_number', '')} | {lvl}", expanded=True):
                        st.markdown(f'<div class="bs-quote">{item.get("quote", "")}</div>', unsafe_allow_html=True)
                        st.markdown(f'<div style="text-align:right;direction:rtl;">{item.get("explanation", "")}</div>', unsafe_allow_html=True)

elif view == "الفخاخ والسيناريو":
    data = st.session_state.current_data
    if not data:
        st.info("اختر فحصاً من القائمة الجانبية أو نفّذ فحصاً جديداً أولاً.")
    else:
        st.markdown('<div class="bs-section-title">ماذا لو وافقت الآن بدون تعديل؟</div>', unsafe_allow_html=True)
        st.markdown(
            f'<div class="bs-scenario">{data.get("what_if_scenario", "لا يوجد سيناريو متاح.")}</div>',
            unsafe_allow_html=True,
        )
        st.markdown("")
        st.markdown('<div class="bs-section-title">الفخاخ والصياغات الملتبسة</div>', unsafe_allow_html=True)
        traps = data.get("hidden_traps", [])
        if not traps:
            st.caption("لا توجد فخاخ نصية إضافية مرصودة.")
        else:
            for t in traps:
                st.markdown(
                    f'<div class="bs-trap"><strong>{t.get("trap_title", "فخ نصي")}</strong> — {t.get("line_number", "")}<br/>{t.get("detail", "")}</div>',
                    unsafe_allow_html=True,
                )

elif view == "الإحصائيات":
    data = st.session_state.current_data
    if not data or not data.get("clauses"):
        st.info("لا توجد بنود تحليلية لعرض الإحصائيات.")
    else:
        df = pd.DataFrame(data["clauses"])
        c1, c2 = st.columns(2, gap="large")
        with c1:
            render_horizontal_bars(df["category"].value_counts().to_dict(), "التوزيع حسب التصنيف")
        with c2:
            render_horizontal_bars(df["risk_level"].value_counts().to_dict(), "التوزيع حسب مستوى الخطورة")

        st.divider()
        st.markdown('<div class="bs-section-title">جدول البنود المرصودة</div>', unsafe_allow_html=True)
        st.dataframe(
            df[["line_number", "category", "risk_level", "quote", "explanation"]].rename(
                columns={
                    "line_number": "السطر",
                    "category": "التصنيف",
                    "risk_level": "الخطورة",
                    "quote": "النص الأصلي",
                    "explanation": "الشرح بالعربية",
                }
            ),
            use_container_width=True,
            hide_index=True,
        )

elif view == "المقارنة":
    scans = get_all_scans()
    if len(scans) < 2:
        st.info("احفظ مستندين على الأقل في السجل للمقارنة بينهما.")
    else:
        opts = {f"#{s[0]} — {s[1]} ({s[3]}%)": s[0] for s in scans}
        c_a, c_b = st.columns(2)
        with c_a:
            pick_a = st.selectbox("المستند الأول", list(opts.keys()), index=0)
        with c_b:
            pick_b = st.selectbox("المستند الثاني", list(opts.keys()), index=min(1, len(opts) - 1))

        ra = get_scan_by_id(opts[pick_a])
        rb = get_scan_by_id(opts[pick_b])
        if ra and rb:
            da = json.loads(ra[5])
            db = json.loads(rb[5])
            sca = int(da.get("risk_score", 0))
            scb = int(db.get("risk_score", 0))
            diff = scb - sca
            st.metric("فارق درجة الخطورة", f"{scb}% مقابل {sca}%", delta=f"{diff:+d}", delta_color="inverse")

            left, right = st.columns(2)
            with left:
                st.markdown(f'<div class="bs-card"><strong>{ra[1]}</strong><br/>التوصية: {da.get("decision_verdict", "-")}<br/>عدد البنود: {len(da.get("clauses", []))}<br/><br/>{da.get("quick_summary", "")}</div>', unsafe_allow_html=True)
            with right:
                st.markdown(f'<div class="bs-card"><strong>{rb[1]}</strong><br/>التوصية: {db.get("decision_verdict", "-")}<br/>عدد البنود: {len(db.get("clauses", []))}<br/><br/>{db.get("quick_summary", "")}</div>', unsafe_allow_html=True)

elif view == "التفاوض والملاحظات":
    data = st.session_state.current_data
    if not data:
        st.info("اختر مستنداً أو نفّذ فحصاً أولاً.")
    else:
        clauses = data.get("clauses", [])
        questions = data.get("negotiation_questions", [])

        st.markdown('<div class="bs-section-title">قائمة مراجعة البنود</div>', unsafe_allow_html=True)
        done_cnt = 0
        for idx, c in enumerate(clauses):
            if st.checkbox(
                f"{c.get('line_number', '')} — {c.get('category', '')}: {c.get('explanation', '')[:85]}",
                key=f"chk_{st.session_state.current_scan_id}_{idx}",
            ):
                done_cnt += 1
        if clauses:
            st.progress(done_cnt / len(clauses), text=f"تمت مراجعة {done_cnt} من {len(clauses)} بنود")

        if questions:
            st.divider()
            st.markdown('<div class="bs-section-title">أسئلة التفاوض المقترحة</div>', unsafe_allow_html=True)
            for idx, q in enumerate(questions, 1):
                st.markdown(f'<div class="bs-q"><strong>{idx}.</strong> {q}</div>', unsafe_allow_html=True)

            st.markdown('<div class="bs-section-title">مسودة خطاب التفاوض</div>', unsafe_allow_html=True)
            letter = build_negotiation_letter(st.session_state.current_title, data)
            st.text_area("خطاب التفاوض", value=letter, height=200, label_visibility="collapsed")
            st.download_button(
                "تحميل الخطاب (.txt)",
                data=letter.encode("utf-8"),
                file_name="negotiation_letter.txt",
                mime="text/plain",
            )

        st.divider()
        st.markdown('<div class="bs-section-title">ملاحظاتك الخاصة</div>', unsafe_allow_html=True)
        notes_val = st.text_area("ملاحظات", value=st.session_state.current_notes, height=100, label_visibility="collapsed")
        if st.button("حفظ الملاحظات"):
            st.session_state.current_notes = notes_val
            if st.session_state.current_scan_id:
                update_scan_notes(st.session_state.current_scan_id, notes_val)
                st.success("تم حفظ ملاحظاتك.")

"""Single-file Agentic AI desktop chatbot: Tkinter + LangChain + LangGraph + Ollama + Excel."""
import os, threading, queue
from datetime import datetime
import tkinter as tk
from tkinter import ttk, filedialog, messagebox
import pandas as pd
from langchain_core.tools import tool
from langchain_ollama import ChatOllama
from langgraph.prebuilt import create_react_agent

APP_TITLE = "Agentic AI | Financial Intelligence"
DEFAULT_WORKBOOK = os.path.join(os.path.dirname(os.path.abspath(__file__)), "Fujairah_Tower_And_Generator_NOC_50_Records_Dataset.xlsx")
OLLAMA_MODEL = "llama3.1:8b"  # Change to another Ollama tool-capable model if required.
OLLAMA_URL = "http://localhost:11434"
DATA = {"tower": None, "noc": None, "workbook": None}
ui_queue = queue.Queue()
agent = None


def load_workbook_data(path):
    xls = pd.ExcelFile(path)
    required = ["Fujairah_50Floor_Dataset", "Generator_NOC_50_Records"]
    missing = [s for s in required if s not in xls.sheet_names]
    if missing:
        raise ValueError("Missing worksheet(s): " + ", ".join(missing))
    tower = pd.read_excel(path, sheet_name=required[0], skiprows=3)
    noc = pd.read_excel(path, sheet_name=required[1], skiprows=3)
    tower = tower.dropna(how="all").dropna(axis=1, how="all")
    noc = noc.dropna(how="all").dropna(axis=1, how="all")
    tower.columns = [str(c).strip() for c in tower.columns]
    noc.columns = [str(c).strip() for c in noc.columns]
    DATA.update(tower=tower, noc=noc, workbook=path)
    return tower, noc


def frame(which):
    if DATA[which] is None:
        raise ValueError("Load the Excel workbook first using the Load Excel button.")
    return DATA[which]


def num_sum(df, col):
    return float(pd.to_numeric(df[col], errors="coerce").fillna(0).sum()) if col in df else None


def num_mean(df, col):
    if col not in df: return None
    s = pd.to_numeric(df[col], errors="coerce").dropna()
    return float(s.mean()) if len(s) else None


def fmt(value):
    if value is None: return "Not available (column not found)"
    return f"{value:,.2f}" if isinstance(value, (int, float)) else str(value)


@tool
def workbook_overview() -> str:
    """Return workbook name, row counts, and exact column names for both datasets."""
    t, n = frame("tower"), frame("noc")
    return (f"Workbook: {DATA['workbook']}\nTower records: {len(t)}\nTower columns: {', '.join(t.columns)}\n"
            f"Generator NOC records: {len(n)}\nNOC columns: {', '.join(n.columns)}")


@tool
def tower_financial_kpis() -> str:
    """Calculate Fujairah tower allocated budget, actual spend, variance, GFA, completion and unit totals."""
    d = frame("tower")
    budget, spend = num_sum(d, "Allocated_Budget_AED"), num_sum(d, "Actual_Spend_AED")
    result = {
        "Records": len(d), "Allocated budget AED": budget, "Actual spend AED": spend,
        "Remaining budget AED (allocated less actual)": budget - spend if budget is not None and spend is not None else None,
        "Source cost variance total AED": num_sum(d, "Cost_Variance_AED"),
        "Total allocated GFA m2": num_sum(d, "Allocated_GFA_m2"),
        "Average completion percent": num_mean(d, "Completion_Pct"),
        "Residential units": num_sum(d, "Residential_Units"),
        "EU off-plan units sold": num_sum(d, "EU_OffPlan_Units_Sold")}
    return "TOWER KPI RESULTS (calculated from worksheet):\n" + "\n".join(f"{k}: {fmt(v)}" for k,v in result.items())


@tool
def tower_risk_analysis() -> str:
    """Summarize floor records by Risk_Rating and list high-risk floors with cost and completion."""
    d = frame("tower")
    if "Risk_Rating" not in d: return "Risk_Rating column not found."
    counts = d["Risk_Rating"].fillna("Unspecified").astype(str).value_counts().to_dict()
    cols = [c for c in ["Floor_Level", "Risk_Rating", "Cost_Variance_AED", "Completion_Pct", "Project_Phase"] if c in d]
    high = d[d["Risk_Rating"].astype(str).str.contains("high", case=False, na=False)]
    return "Risk counts: " + str(counts) + "\nHigh-risk records:\n" + (high[cols].to_string(index=False) if len(high) else "No High risk records identified.")


@tool
def tower_phase_analysis() -> str:
    """Summarize tower allocated budget, actual spend and average completion by Project_Phase."""
    d = frame("tower")
    required = ["Project_Phase", "Allocated_Budget_AED", "Actual_Spend_AED", "Completion_Pct"]
    missing = [c for c in required if c not in d]
    if missing: return "Required columns missing: " + ", ".join(missing)
    out = d.groupby("Project_Phase", dropna=False).agg(
        Records=("Project_Phase", "size"), Allocated_Budget_AED=("Allocated_Budget_AED", "sum"),
        Actual_Spend_AED=("Actual_Spend_AED", "sum"), Average_Completion_Pct=("Completion_Pct", "mean"))
    return out.to_string()


@tool
def noc_financial_kpis() -> str:
    """Calculate Generator NOC record count, fees, average turnaround and dispatched count."""
    d = frame("noc")
    dispatched = "Step15_NOC_Dispatched"
    result = {"NOC records": len(d), "Total estimated fees AED": num_sum(d, "Step6_Estimated_Fee_AED"),
              "Average turnaround hours": num_mean(d, "Total_Turnaround_Hours"),
              "Average generator capacity kVA": num_mean(d, "Generator_Capacity_kVA")}
    if dispatched in d:
        result["Dispatch status counts"] = d[dispatched].fillna("Blank").astype(str).value_counts().to_dict()
    return "GENERATOR NOC KPI RESULTS:\n" + "\n".join(f"{k}: {fmt(v)}" for k,v in result.items())


@tool
def noc_pending_records(stage: str = "all") -> str:
    """List NOC records with pending or incomplete workflow stages. stage may be all, finance, HOS, payment, dispatch, or documents."""
    d = frame("noc")
    mapping = {"finance":"Step10_Finance_Approval", "hos":"Step9_HOS_Approval", "payment":"Step12_Payment_Verified",
               "dispatch":"Step15_NOC_Dispatched", "documents":"Step2_Doc_Verification"}
    selected = list(mapping.values()) if stage.lower() == "all" else [mapping.get(stage.lower())]
    selected = [c for c in selected if c and c in d]
    if not selected: return "No matching workflow column found. Available stages: " + ", ".join(mapping)
    mask = pd.Series(False, index=d.index)
    for c in selected:
        s = d[c].fillna("").astype(str).str.strip().str.lower()
        mask |= s.eq("") | s.str.contains("pending|no|incomplete|not|false", regex=True)
    idcols = [c for c in ["NOC_Record_ID", "Service_Request_SR", "Applicant_Company"] if c in d]
    cols = list(dict.fromkeys(idcols + selected))
    return f"Potential pending/incomplete records: {int(mask.sum())}\n" + (d.loc[mask, cols].to_string(index=False) if mask.any() else "No matching pending records found using the selected text rules.")


@tool
def noc_sap_payment_analysis() -> str:
    """Analyze SAP order, quotation, invoice references and payment verification status."""
    d = frame("noc")
    cols = ["Step7_SAP_Order_No", "Step8_SAP_Quotation_No", "Step11_SAP_Invoice_No", "Step12_Payment_Verified"]
    existing = [c for c in cols if c in d]
    if not existing: return "SAP/payment columns not found."
    lines = [f"Records: {len(d)}"]
    for c in existing:
        s = d[c]
        blank = int(s.isna().sum() + s.astype(str).str.strip().eq("").sum())
        lines.append(f"{c}: populated={len(d)-blank}; blank={blank}; values={s.fillna('Blank').astype(str).value_counts().head(12).to_dict()}")
    return "\n".join(lines)


@tool
def search_dataset(dataset: str, column: str, value: str) -> str:
    """Find records where a column contains a text value. dataset must be tower or noc; provide exact column name."""
    key = dataset.strip().lower()
    if key not in ("tower", "noc"): return "dataset must be 'tower' or 'noc'."
    d = frame(key)
    if column not in d.columns: return "Column not found. Available columns: " + ", ".join(d.columns)
    matches = d[d[column].astype(str).str.contains(value, case=False, na=False)]
    return f"Matched {len(matches)} records:\n" + matches.head(50).to_string(index=False)


TOOLS = [workbook_overview, tower_financial_kpis, tower_risk_analysis, tower_phase_analysis,
         noc_financial_kpis, noc_pending_records, noc_sap_payment_analysis, search_dataset]

SYSTEM_PROMPT = """You are an Agentic AI financial and operational analyst for the Fujairah Tower and Generator NOC datasets.
Use tools for all dataset-specific facts, calculations, counts, totals, exceptions and record searches. Never invent numbers.
The workbook contains two primary datasets: Fujairah_50Floor_Dataset and Generator_NOC_50_Records.
Use AED for financial amounts. Distinguish source values, calculated values and assumptions. Explain formulas briefly.
For pending workflow stages, inspect actual status values; do not assume every value other than 'approved' is pending without explaining the rule.
Do not claim to approve payments, grant HOS/Finance approval, sign NOCs, dispatch documents, or change SAP records. You are read-only analytics.
If the user asks something unsupported by available columns, say so and identify the missing field. Present concise executive-ready answers."""


def build_agent():
    llm = ChatOllama(model=OLLAMA_MODEL, base_url=OLLAMA_URL, temperature=0)
    return create_react_agent(llm, TOOLS, prompt=SYSTEM_PROMPT)


class ChatApp:
    def __init__(self, root):
        self.root = root
        self.root.title(APP_TITLE)
        self.root.geometry("1120x780")
        self.root.minsize(850, 620)
        self.root.configure(bg="#0B1220")
        self.messages = []
        self._build_ui()
        self.root.after(100, self._poll_queue)
        if os.path.exists(DEFAULT_WORKBOOK):
            self.load_file(DEFAULT_WORKBOOK)
        else:
            self._append("SYSTEM", "Load your Excel workbook to begin. Ollama must be running locally.")

    def _build_ui(self):
        style = ttk.Style()
        style.theme_use("clam")
        style.configure("TButton", padding=8, font=("Segoe UI", 10))
        style.configure("TCombobox", padding=6)
        header = tk.Frame(self.root, bg="#121D2E", padx=18, pady=14)
        header.pack(fill="x")
        tk.Label(header, text="AGENTIC AI", bg="#121D2E", fg="#19C6B4", font=("Segoe UI", 19, "bold")).pack(anchor="w")
        tk.Label(header, text="FINANCIAL INTELLIGENCE  |  POWER BI DATASET ANALYST", bg="#121D2E", fg="#EDF4FF", font=("Segoe UI", 10)).pack(anchor="w", pady=(3,0))
        toolbar = tk.Frame(self.root, bg="#0B1220", padx=14, pady=10)
        toolbar.pack(fill="x")
        ttk.Button(toolbar, text="Load Excel Workbook", command=self.choose_file).pack(side="left")
        ttk.Button(toolbar, text="Check Ollama", command=self.check_ollama).pack(side="left", padx=8)
        ttk.Button(toolbar, text="Clear Chat", command=self.clear_chat).pack(side="left")
        self.file_label = tk.Label(toolbar, text="No workbook loaded", bg="#0B1220", fg="#A8B7CE", font=("Segoe UI", 9))
        self.file_label.pack(side="left", padx=14)
        self.chat = tk.Text(self.root, bg="#101B2B", fg="#EDF4FF", insertbackground="white", wrap="word", relief="flat", padx=16, pady=14, font=("Segoe UI", 10), state="disabled")
        self.chat.pack(fill="both", expand=True, padx=14, pady=(2,10))
        self.chat.tag_config("user", foreground="#55A5FF", font=("Segoe UI", 10, "bold"))
        self.chat.tag_config("assistant", foreground="#19C6B4", font=("Segoe UI", 10, "bold"))
        self.chat.tag_config("system", foreground="#F5B942", font=("Segoe UI", 9, "bold"))
        self.chat.tag_config("body", foreground="#EDF4FF")
        quick = tk.Frame(self.root, bg="#0B1220", padx=14)
        quick.pack(fill="x")
        for label, query in [("Tower KPIs", "Calculate all Fujairah Tower financial KPIs."),
                             ("Tower Risks", "Identify high-risk floors and summarize project risks."),
                             ("NOC KPIs", "Calculate Generator NOC financial and turnaround KPIs."),
                             ("Pending NOCs", "Find pending or incomplete Generator NOC workflow records.")]:
            ttk.Button(quick, text=label, command=lambda q=query: self.quick_ask(q)).pack(side="left", padx=(0,7), pady=5)
        bottom = tk.Frame(self.root, bg="#121D2E", padx=14, pady=12)
        bottom.pack(fill="x", side="bottom")
        self.entry = tk.Entry(bottom, bg="#203049", fg="#FFFFFF", insertbackground="white", relief="flat", font=("Segoe UI", 11))
        self.entry.pack(side="left", fill="x", expand=True, ipady=10, padx=(0,10))
        self.entry.bind("<Return>", lambda event: self.send_message())
        self.send_btn = ttk.Button(bottom, text="Send", command=self.send_message)
        self.send_btn.pack(side="right")
        self.status = tk.Label(self.root, text="Ready", bg="#0B1220", fg="#A8B7CE", anchor="w", padx=16, pady=5, font=("Segoe UI", 8))
        self.status.pack(fill="x", side="bottom")

    def _append(self, role, text):
        self.chat.configure(state="normal")
        tag = {"YOU":"user", "AGENT":"assistant", "SYSTEM":"system"}.get(role, "body")
        self.chat.insert("end", f"\n{role}\n", tag)
        self.chat.insert("end", text + "\n", "body")
        self.chat.see("end")
        self.chat.configure(state="disabled")

    def choose_file(self):
        path = filedialog.askopenfilename(title="Select financial Excel workbook", filetypes=[("Excel files", "*.xlsx *.xls")])
        if path: self.load_file(path)

    def load_file(self, path):
        try:
            t, n = load_workbook_data(path)
            self.file_label.config(text=os.path.basename(path))
            self._append("SYSTEM", f"Workbook loaded successfully. Tower: {len(t)} records; Generator NOC: {len(n)} records. Header row detected at Excel row 4.")
            self.status.config(text="Workbook ready | Read-only analytics mode")
        except Exception as exc:
            messagebox.showerror("Workbook loading error", str(exc))

    def check_ollama(self):
        def worker():
            try:
                import requests
                r = requests.get(OLLAMA_URL + "/api/tags", timeout=5)
                r.raise_for_status()
                names = [m.get("name", "") for m in r.json().get("models", [])]
                ui_queue.put(("status", "Ollama connected. Installed models: " + (", ".join(names) or "none")))
            except Exception as exc:
                ui_queue.put(("status", "Ollama connection failed: " + str(exc)))
        threading.Thread(target=worker, daemon=True).start()

    def clear_chat(self):
        self.chat.configure(state="normal"); self.chat.delete("1.0", "end"); self.chat.configure(state="disabled")
        self.messages = []

    def quick_ask(self, query):
        self.entry.delete(0, "end"); self.entry.insert(0, query); self.send_message()

    def send_message(self):
        global agent
        query = self.entry.get().strip()
        if not query: return
        if DATA["tower"] is None or DATA["noc"] is None:
            messagebox.showwarning("Load workbook", "Please load the Excel workbook first."); return
        self.entry.delete(0, "end")
        self._append("YOU", query)
        self.send_btn.config(state="disabled")
        self.status.config(text="Agent is reasoning and using data tools...")
        threading.Thread(target=self._run_agent, args=(query,), daemon=True).start()

    def _run_agent(self, query):
        global agent
        try:
            if agent is None: agent = build_agent()
            result = agent.invoke({"messages": [{"role": "user", "content": query}]}, config={"recursion_limit": 12})
            answer = result["messages"][-1].content
            ui_queue.put(("answer", answer if isinstance(answer, str) else str(answer)))
        except Exception as exc:
            ui_queue.put(("answer", "Agent error: " + str(exc) + "\n\nCheck that Ollama is running, the model is downloaded, and the Python packages are installed."))

    def _poll_queue(self):
        try:
            while True:
                kind, value = ui_queue.get_nowait()
                if kind == "answer":
                    self._append("AGENT", value)
                    self.send_btn.config(state="normal")
                    self.status.config(text="Ready | Answers are based on loaded Excel data and available analysis tools")
                elif kind == "status":
                    self.status.config(text=value)
                    self._append("SYSTEM", value)
        except queue.Empty:
            pass
        self.root.after(100, self._poll_queue)


if __name__ == "__main__":
    root = tk.Tk()
    app = ChatApp(root)
    root.mainloop()

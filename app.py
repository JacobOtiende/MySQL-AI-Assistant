import gradio as gr
from openai import OpenAI
import mysql.connector
import json
import re
import os
from dotenv import load_dotenv


# ============================================================
# DATABASE CREDENTIALS — replace with your actual credentials
# or set them as Hugging Face Space Secrets (recommended)
# ============================================================
DB_CONFIG = {
    "host": os.getenv("DB_HOST"),
    "user": os.getenv("DB_USER"),
    "password": os.getenv("DB_PASSWORD"),
    "database": os.getenv("DB_NAME"),
    "port": int(os.getenv("DB_PORT")),
}
# ============================================================

load_dotenv(override=True)

OPENAI_API_KEY = os.getenv("OPENAI_API_KEY")

if not OPENAI_API_KEY:
    raise ValueError("OPENAI_API_KEY not found in .env file")

client = OpenAI(api_key=OPENAI_API_KEY)


# ─── Database helpers ────────────────────────────────────────

def get_db_schema() -> str:
    """Fetch all table schemas from the connected MySQL database."""
    try:
        conn = mysql.connector.connect(**DB_CONFIG)
        cursor = conn.cursor()
        cursor.execute("SHOW TABLES")
        tables = [row[0] for row in cursor.fetchall()]
        schema_parts = []
        for table in tables:
            cursor.execute(f"SHOW CREATE TABLE `{table}`")
            row = cursor.fetchone()
            schema_parts.append(row[1])
        cursor.close()
        conn.close()
        return "\n\n".join(schema_parts)
    except Exception as e:
        return f"Error fetching schema: {e}"


def execute_query(sql: str):
    """Run a SELECT query and return (columns, rows) or raise on error."""
    conn = mysql.connector.connect(**DB_CONFIG)
    cursor = conn.cursor()
    try:
        cursor.execute(sql)
        columns = [desc[0] for desc in cursor.description] if cursor.description else []
        rows = cursor.fetchall()
        return columns, rows
    finally:
        cursor.close()
        conn.close()


def test_connection() -> str:
    try:
        conn = mysql.connector.connect(**DB_CONFIG)
        conn.close()
        return "✅ Connected to MySQL successfully"
    except Exception as e:
        return f"❌ Connection failed: {e}"


# ─── LLM helpers ─────────────────────────────────────────────

SYSTEM_PROMPT = """You are an expert MySQL assistant. Given a user question and the database schema, you:
1. Generate the correct MySQL SELECT query
2. Provide a brief explanation of what the query does

Always respond with ONLY valid JSON in this exact format (no markdown, no extra text):
{{
  "sql": "SELECT ... your query here ...",
  "explanation": "Brief explanation of what this query does and what data it retrieves"
}}

Rules:
- Only generate SELECT queries (no INSERT, UPDATE, DELETE, DROP, etc.)
- Use proper MySQL syntax
- Use backticks for table and column names if they contain spaces or reserved words
- Limit results to 100 rows maximum unless the user specifies otherwise (add LIMIT 100)
- Always use the exact table and column names from the schema provided

Schema:
{schema}
"""

INTERPRET_PROMPT = """You are a data analyst. The user asked: "{question}"

The SQL query executed was:
{sql}

The results returned {row_count} row(s). Here is a sample of the data (up to 10 rows):
{sample_data}

Provide a clear, concise natural-language interpretation of these results. 
Be specific — mention actual values, counts, or patterns you observe.
Keep it to 2-4 sentences."""


def generate_sql(question: str, schema: str) -> dict:
    response = client.chat.completions.create(
        model="gpt-4o-mini",  # you can change to gpt-4o if needed
        messages=[
            {
                "role": "system",
                "content": SYSTEM_PROMPT.format(schema=schema),
            },
            {
                "role": "user",
                "content": question,
            },
        ],
        temperature=0,
    )

    raw = response.choices[0].message.content.strip()
    raw = re.sub(r"```json|```", "", raw).strip()

    return json.loads(raw)


def interpret_results(question: str, sql: str, columns: list, rows: list) -> str:
    sample = [dict(zip(columns, row)) for row in rows[:10]]

    response = client.chat.completions.create(
        model="gpt-4o-mini",
        messages=[
            {
                "role": "user",
                "content": INTERPRET_PROMPT.format(
                    question=question,
                    sql=sql,
                    row_count=len(rows),
                    sample_data=json.dumps(sample, indent=2, default=str),
                ),
            }
        ],
        temperature=0.3,
    )

    return response.choices[0].message.content.strip()


# ─── Core pipeline ────────────────────────────────────────────

def run_rag_pipeline(question: str, history: list, schema_cache: str):
    if not question.strip():
        yield history, schema_cache, "", "", gr.update()
        return

    # Get or refresh schema
    schema = schema_cache or get_db_schema()

    history = history + [{"role": "user", "content": question}]
    yield history, schema, "⏳ Generating SQL...", "", gr.update(interactive=False)

    try:
        parsed = generate_sql(question, schema)
        sql = parsed.get("sql", "")
        explanation = parsed.get("explanation", "")
    except Exception as e:
        history = history + [{"role": "assistant", "content": f"❌ Failed to generate SQL: {e}"}]
        yield history, schema, "", "", gr.update(interactive=True)
        return

    yield history, schema, f"⏳ Executing query...", sql, gr.update(interactive=False)

    try:
        columns, rows = execute_query(sql)
    except Exception as e:
        history = history + [{
            "role": "assistant",
            "content": f"**SQL Generated:**\n```sql\n{sql}\n```\n\n**Explanation:** {explanation}\n\n❌ **Query Error:** {e}",
        }]
        yield history, schema, "", sql, gr.update(interactive=True)
        return

    yield history, schema, "⏳ Interpreting results...", sql, gr.update(interactive=False)

    interpretation = ""
    if rows:
        try:
            interpretation = interpret_results(question, sql, columns, rows)
        except Exception:
            interpretation = f"Returned {len(rows)} row(s)."
    else:
        interpretation = "The query returned no results."

    # Build table markdown
    if rows:
        col_str = " | ".join(columns)
        sep_str = " | ".join(["---"] * len(columns))
        row_strs = []
        for r in rows[:50]:
            row_strs.append(" | ".join(str(v) if v is not None else "NULL" for v in r))
        table_md = f"| {col_str} |\n| {sep_str} |\n" + "\n".join(f"| {r} |" for r in row_strs)
        if len(rows) > 50:
            table_md += f"\n\n_Showing 50 of {len(rows)} rows._"
    else:
        table_md = "_No rows returned._"

    assistant_msg = (
        f"**💡 Explanation:** {explanation}\n\n"
        f"**🔍 Interpretation:** {interpretation}\n\n"
        f"**📊 Results ({len(rows)} rows):**\n\n{table_md}"
    )

    history = history + [{"role": "assistant", "content": assistant_msg}]
    yield history, schema, "", sql, gr.update(interactive=True)


# ─── Gradio UI ────────────────────────────────────────────────

CSS = """
body { font-family: 'Segoe UI', sans-serif; }
.sql-box textarea { font-family: 'Courier New', monospace !important; font-size: 13px !important; background: #0d1117 !important; color: #c9d1d9 !important; }
.status-box { font-style: italic; color: #6b7280; }
footer { display: none !important; }
"""

with gr.Blocks(css=CSS, title="SQL RAG — Natural Language to MySQL") as demo:

    schema_state = gr.State("")

    gr.Markdown("""
# 🗄️ SQL RAG — Natural Language → MySQL
Ask questions about your database in plain English. The app generates SQL, executes it, and interprets the results.
    """)

    with gr.Row():
        conn_btn = gr.Button("🔌 Test DB Connection", variant="secondary", scale=0)
        conn_status = gr.Textbox(label="", placeholder="Click to test connection…", interactive=False, scale=1)
        schema_btn = gr.Button("🔄 Refresh Schema", variant="secondary", scale=0)

    chatbot = gr.Chatbot(
        label="Conversation",
        height=480,
    )

    with gr.Row():
        question_input = gr.Textbox(
            placeholder="e.g. Show me the top 10 customers by total order value",
            label="Your Question",
            scale=5,
            lines=1,
        )
        submit_btn = gr.Button("⚡ Ask", variant="primary", scale=1)

    with gr.Row():
        status_box = gr.Textbox(label="Status", interactive=False, elem_classes=["status-box"], scale=2)
        clear_btn = gr.Button("🗑️ Clear Chat", scale=0)

    sql_box = gr.Textbox(
        label="Generated SQL",
        interactive=False,
        lines=4,
        elem_classes=["sql-box"],
    )

    gr.Markdown("""
---
### 💡 Tips
- Questions work best when they match your actual table/column names
- Click **Refresh Schema** after schema changes
- Set DB credentials as **HF Space Secrets** (Settings → Secrets): `DB_HOST`, `DB_USER`, `DB_PASSWORD`, `DB_NAME`, `ANTHROPIC_API_KEY`
    """)

    # Events
    conn_btn.click(test_connection, outputs=conn_status)

    def refresh_schema():
        s = get_db_schema()
        return s, "✅ Schema refreshed" if not s.startswith("Error") else s

    schema_btn.click(refresh_schema, outputs=[schema_state, conn_status])

    submit_btn.click(
        run_rag_pipeline,
        inputs=[question_input, chatbot, schema_state],
        outputs=[chatbot, schema_state, status_box, sql_box, submit_btn],
    ).then(lambda: "", outputs=question_input)

    question_input.submit(
        run_rag_pipeline,
        inputs=[question_input, chatbot, schema_state],
        outputs=[chatbot, schema_state, status_box, sql_box, submit_btn],
    ).then(lambda: "", outputs=question_input)

    clear_btn.click(lambda: ([], ""), outputs=[chatbot, status_box])

if __name__ == "__main__":
    demo.launch()

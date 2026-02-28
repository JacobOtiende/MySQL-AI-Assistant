---
title: DBChat_AI2
app_file: app.py
sdk: gradio
sdk_version: 6.8.0
---

# 🗄️ SQL RAG — Natural Language → MySQL

Ask plain-English questions about your MySQL database. The app uses OpenAI GPT models to:

1. **Generate** the correct SQL query from your question
2. **Execute** the query against your MySQL database
3. **Interpret** the results in natural language

## 🚀 Deployment on Hugging Face Spaces

### Step 1 — Create a new Space
1. Go to [huggingface.co/spaces](https://huggingface.co/spaces) → **Create new Space**
2. Choose **Gradio** as the SDK
3. Set visibility (public or private)

### Step 2 — Upload files
Upload these three files to the Space repository:
```
app.py
requirements.txt
README.md
```

### Step 3 — Add Secrets (recommended over hardcoding)
In your Space → **Settings → Variables and Secrets**, add:

| Secret Name      | Value                        |
|------------------|------------------------------|
| `OPENAI_API_KEY` | openAI key    |
| `DB_HOST`        | My MySQL host              |
| `DB_PORT`        | `3306` (or custom port) |
| `DB_USER`        | My MySQL username          |
| `DB_PASSWORD`    | My MySQL password          |
| `DB_NAME`        | My database name           |

> ⚠️ **Never hardcode credentials in `app.py`** — use Secrets instead.

### Step 4 — MySQL Accessibility
Your MySQL instance must be **publicly accessible** from HF Spaces .  
Options:
- Use a cloud-hosted MySQL (PlanetScale, Railway, AWS RDS with public endpoint, etc.)
- Open your server's port 3306 to inbound connections and whitelist `0.0.0.0/0` or HF's IPs

### Step 5 — Launch 🎉
Once files are uploaded and secrets set, the Space will build automatically. Click **Test DB Connection** to verify.

## 🧱 Architecture

```
User question
     │
     ▼
OpenAI GPT model          ← database schema injected as context
  generates SQL
     │
     ▼
MySQL database
  executes query
     │
     ▼
OpenAI GPT model
  interprets results
     │
     ▼
Gradio UI — shows SQL + table + plain-English answer
```

## 📦 Dependencies
- `gradio` — UI framework
- `openai` — OpenAI API client
- `mysql-connector-python` — MySQL driver
- `python-dotenv` — environment variable management

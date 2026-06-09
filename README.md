# Project 06 — LLM-Powered SQL Query Generator

Convert natural language questions into validated, executable SQL queries. Schema-aware, dialect-aware, with safety validation and optional execution against sample data.

## What this teaches you

| Concept | Where to look |
|---|---|
| Schema-aware prompting | `build_sql_prompt()` — schema injected into prompt |
| LLM-generated code validation | `validate_sql()` — safety checks before execution |
| Code execution from LLM output | `execute_sql()` — runs against real SQLite DB |
| SQL injection prevention | Blocking DROP/DELETE/UPDATE/INSERT |
| Dialect-aware generation | `dialect` parameter changes syntax instructions |

## Architecture

```
Natural language question
          │
          ▼
  build_sql_prompt()
    ├── injects full DB schema
    ├── specifies SQL dialect
    └── requests explanation + warnings
          │
          ▼
  Claude Sonnet           ← generates SQL + explanation
          │
          ▼
  validate_sql()          ← blocks dangerous operations
          │
          ▼
  execute_sql() (optional) ← runs against SQLite sample DB
          │
          ▼
  QueryResponse
    ├── sql
    ├── explanation
    ├── warnings
    └── results (if executed)
```

## Why schema injection matters

Without the schema, the model guesses table/column names and gets them wrong. With the schema, it generates accurate SQL the first time. This is the same principle as RAG — give the model the context it needs instead of hoping it already knows.

## Quickstart

```bash
pip install -r requirements.txt
export ANTHROPIC_API_KEY=sk-ant-...
uvicorn app.main:app --reload

# Generate SQL (no execution)
curl -X POST http://localhost:8000/generate \
  -H "Content-Type: application/json" \
  -d '{"question": "Show all customers from the Netherlands", "schema_name": "ecommerce"}'

# Generate AND execute against sample data
curl -X POST http://localhost:8000/generate \
  -H "Content-Type: application/json" \
  -d '{"question": "Top 3 products by revenue", "schema_name": "ecommerce", "execute": true}'

# Run all example queries
python examples/sample_queries.py

# Run tests
pytest tests/ -v
pytest tests/ -v -m integration
```

## Sample questions to try

| Complexity | Question |
|---|---|
| Simple | "Show all customers from the Netherlands" |
| Aggregation | "How many orders does each customer have?" |
| Join | "Show each customer's name and total spending" |
| Analytics | "What are the top 3 best-selling products by revenue?" |
| Time | "How many orders were placed each month in 2024?" |
| Complex | "Which customers have spent more than €500 in total?" |

## Security model

The generator only allows `SELECT` queries. Any generated SQL containing `DROP`, `DELETE`, `UPDATE`, `INSERT`, `ALTER`, `TRUNCATE`, or `CREATE` is rejected with a 400 error before execution.

This is a hard guard in `validate_sql()` — even if the model generates a destructive query, it never reaches the database.

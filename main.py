from fastapi import FastAPI, HTTPException
from fastapi.middleware.cors import CORSMiddleware
from pydantic import BaseModel
from typing import Optional
import anthropic
import sqlite3
import json
import re
import os
import tempfile

app = FastAPI(title="LLM-Powered SQL Query Generator", version="1.0.0")

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_methods=["*"],
    allow_headers=["*"],
)

client = anthropic.Anthropic()


# ── Sample database schema (e-commerce) ───────────────────────────────────────
# In production this would be read dynamically from your actual database.

ECOMMERCE_SCHEMA = """
TABLE customers (
    id          INTEGER PRIMARY KEY,
    name        TEXT NOT NULL,
    email       TEXT UNIQUE,
    country     TEXT,
    created_at  DATE
)

TABLE products (
    id          INTEGER PRIMARY KEY,
    name        TEXT NOT NULL,
    category    TEXT,
    price       DECIMAL(10,2),
    stock       INTEGER
)

TABLE orders (
    id          INTEGER PRIMARY KEY,
    customer_id INTEGER REFERENCES customers(id),
    created_at  DATE,
    status      TEXT,   -- pending, shipped, delivered, cancelled
    total       DECIMAL(10,2)
)

TABLE order_items (
    id          INTEGER PRIMARY KEY,
    order_id    INTEGER REFERENCES orders(id),
    product_id  INTEGER REFERENCES products(id),
    quantity    INTEGER,
    unit_price  DECIMAL(10,2)
)
"""

ANALYTICS_SCHEMA = """
TABLE events (
    id          INTEGER PRIMARY KEY,
    user_id     INTEGER,
    event_type  TEXT,   -- page_view, click, purchase, signup
    page        TEXT,
    timestamp   DATETIME,
    session_id  TEXT
)

TABLE users (
    id          INTEGER PRIMARY KEY,
    email       TEXT,
    plan        TEXT,   -- free, pro, enterprise
    signup_date DATE,
    country     TEXT
)

TABLE revenue (
    id          INTEGER PRIMARY KEY,
    user_id     INTEGER REFERENCES users(id),
    amount      DECIMAL(10,2),
    currency    TEXT,
    date        DATE,
    product     TEXT
)
"""

SCHEMAS = {
    "ecommerce": ECOMMERCE_SCHEMA,
    "analytics": ANALYTICS_SCHEMA,
}


# ── Models ─────────────────────────────────────────────────────────────────────

class QueryRequest(BaseModel):
    question: str                           # natural language question
    schema_name: str = "ecommerce"          # which schema to use
    custom_schema: Optional[str] = None     # or provide your own DDL
    dialect: str = "sqlite"                 # sqlite | postgresql | mysql
    execute: bool = False                   # whether to run against sample data


class QueryResponse(BaseModel):
    question: str
    sql: str
    explanation: str
    warnings: list[str]
    executed: bool
    results: Optional[list[dict]] = None
    row_count: Optional[int] = None


# ── Prompt ─────────────────────────────────────────────────────────────────────

def build_sql_prompt(question: str, schema: str, dialect: str) -> str:
    dialect_notes = {
        "sqlite": "Use SQLite syntax. Use strftime() for date functions.",
        "postgresql": "Use PostgreSQL syntax. Use DATE_TRUNC() and EXTRACT() for dates.",
        "mysql": "Use MySQL syntax. Use DATE_FORMAT() and MONTH() for dates.",
    }

    return f"""You are an expert SQL developer. Convert the natural language question into a SQL query.

Database schema:
{schema}

Dialect: {dialect} — {dialect_notes.get(dialect, "")}

Return ONLY valid JSON, no markdown:
{{
  "sql": "<the complete SQL query>",
  "explanation": "<plain English explanation of what the query does and why>",
  "warnings": ["<any assumptions made>", "<potential performance concerns>"]
}}

Rules:
- Write clean, readable SQL with proper indentation
- Use table aliases for joins (c for customers, o for orders, etc.)
- Add comments for complex logic
- Only use tables and columns that exist in the schema
- If the question is ambiguous, state your assumption in warnings
- Never use SELECT * — always name columns explicitly

Question: {question}"""


# ── SQL validation ─────────────────────────────────────────────────────────────

def validate_sql(sql: str, schema_name: str) -> list[str]:
    """Basic safety checks on generated SQL."""
    warnings = []
    sql_upper = sql.upper()

    # Block destructive operations
    dangerous = ["DROP", "DELETE", "UPDATE", "INSERT", "ALTER", "TRUNCATE", "CREATE"]
    for keyword in dangerous:
        if re.search(rf'\b{keyword}\b', sql_upper):
            raise HTTPException(
                status_code=400,
                detail=f"Generated SQL contains '{keyword}' — only SELECT queries are allowed"
            )

    # Warn about potential performance issues
    if "SELECT" in sql_upper and "WHERE" not in sql_upper and "LIMIT" not in sql_upper:
        warnings.append("Query has no WHERE clause or LIMIT — may return large result sets")

    if sql_upper.count("JOIN") > 3:
        warnings.append("Query has 4+ JOINs — review for performance")

    return warnings


# ── Sample data for execution ──────────────────────────────────────────────────

def create_sample_db() -> sqlite3.Connection:
    """Create an in-memory SQLite database with sample e-commerce data."""
    conn = sqlite3.connect(":memory:")
    conn.row_factory = sqlite3.Row
    cur = conn.cursor()

    cur.executescript("""
        CREATE TABLE customers (
            id INTEGER PRIMARY KEY, name TEXT, email TEXT,
            country TEXT, created_at DATE
        );
        CREATE TABLE products (
            id INTEGER PRIMARY KEY, name TEXT, category TEXT,
            price DECIMAL(10,2), stock INTEGER
        );
        CREATE TABLE orders (
            id INTEGER PRIMARY KEY, customer_id INTEGER,
            created_at DATE, status TEXT, total DECIMAL(10,2)
        );
        CREATE TABLE order_items (
            id INTEGER PRIMARY KEY, order_id INTEGER,
            product_id INTEGER, quantity INTEGER, unit_price DECIMAL(10,2)
        );

        INSERT INTO customers VALUES
            (1,'Alice van Berg','alice@example.com','Netherlands','2023-01-15'),
            (2,'Bob Johnson','bob@example.com','Germany','2023-03-22'),
            (3,'Carlos Silva','carlos@example.com','Spain','2023-06-10'),
            (4,'Diana Chen','diana@example.com','Netherlands','2024-01-05'),
            (5,'Erik Smit','erik@example.com','Netherlands','2024-02-14');

        INSERT INTO products VALUES
            (1,'Laptop Pro 15','Electronics',1299.99,45),
            (2,'Wireless Mouse','Electronics',29.99,200),
            (3,'Standing Desk','Furniture',599.99,12),
            (4,'Coffee Maker','Appliances',89.99,78),
            (5,'Python Book','Books',49.99,150);

        INSERT INTO orders VALUES
            (1,1,'2024-01-20','delivered',1329.98),
            (2,2,'2024-02-15','delivered',89.99),
            (3,3,'2024-03-01','shipped',649.98),
            (4,1,'2024-03-10','pending',49.99),
            (5,4,'2024-03-15','delivered',1299.99),
            (6,5,'2024-03-20','cancelled',29.99);

        INSERT INTO order_items VALUES
            (1,1,1,1,1299.99),(2,1,2,1,29.99),
            (3,2,4,1,89.99),
            (4,3,3,1,599.99),(5,3,2,1,49.99),
            (6,4,5,1,49.99),
            (7,5,1,1,1299.99),
            (8,6,2,1,29.99);
    """)
    conn.commit()
    return conn


def execute_sql(sql: str) -> tuple[list[dict], int]:
    """Execute SQL against sample data and return results."""
    conn = create_sample_db()
    try:
        cur = conn.cursor()
        cur.execute(sql)
        rows = cur.fetchmany(100)  # limit to 100 rows
        columns = [d[0] for d in cur.description] if cur.description else []
        results = [dict(zip(columns, row)) for row in rows]
        return results, len(results)
    except sqlite3.Error as e:
        raise HTTPException(status_code=400, detail=f"SQL execution error: {str(e)}")
    finally:
        conn.close()


# ── Endpoint ───────────────────────────────────────────────────────────────────

@app.post("/generate", response_model=QueryResponse)
async def generate_query(req: QueryRequest):
    if not req.question.strip():
        raise HTTPException(status_code=400, detail="question cannot be empty")

    # Resolve schema
    if req.custom_schema:
        schema = req.custom_schema
    elif req.schema_name in SCHEMAS:
        schema = SCHEMAS[req.schema_name]
    else:
        raise HTTPException(
            status_code=400,
            detail=f"schema_name must be one of {list(SCHEMAS.keys())} or provide custom_schema"
        )

    prompt = build_sql_prompt(req.question, schema, req.dialect)

    message = client.messages.create(
        model="claude-sonnet-4-6",
        max_tokens=1024,
        messages=[{"role": "user", "content": prompt}]
    )

    raw = message.content[0].text.strip()
    raw = re.sub(r"^```(?:json)?\s*", "", raw)
    raw = re.sub(r"\s*```$", "", raw)

    try:
        data = json.loads(raw)
    except json.JSONDecodeError:
        raise HTTPException(status_code=500, detail=f"Model returned invalid JSON: {raw[:200]}")

    sql = data["sql"].strip()
    explanation = data.get("explanation", "")
    model_warnings = data.get("warnings", [])

    # Validate SQL safety
    safety_warnings = validate_sql(sql, req.schema_name)
    all_warnings = model_warnings + safety_warnings

    # Optionally execute
    results = None
    row_count = None
    executed = False

    if req.execute and req.schema_name == "ecommerce":
        results, row_count = execute_sql(sql)
        executed = True

    return QueryResponse(
        question=req.question,
        sql=sql,
        explanation=explanation,
        warnings=all_warnings,
        executed=executed,
        results=results,
        row_count=row_count,
    )


@app.get("/schemas")
async def list_schemas():
    return {"schemas": list(SCHEMAS.keys()), "details": SCHEMAS}


@app.get("/health")
async def health():
    return {"status": "ok"}

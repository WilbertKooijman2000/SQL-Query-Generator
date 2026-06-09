"""
Sample questions for testing the SQL generator.
Run after starting the server: python examples/sample_queries.py
"""
import httpx

BASE = "http://localhost:8000"

QUESTIONS = [
    # Simple queries
    ("Simple SELECT", "Show me all customers from the Netherlands"),
    ("Aggregation", "How many orders does each customer have?"),
    ("Filtering", "What products cost more than €100?"),

    # Joins
    ("Join", "Show me each customer's name and their total spending"),
    ("Multi-join", "What are the top 3 best-selling products by revenue?"),

    # Analytics
    ("Time-based", "How many orders were placed each month in 2024?"),
    ("Status filter", "What is the total value of all delivered orders?"),
    ("Complex", "Which customers have spent more than €500 in total?"),
]

if __name__ == "__main__":
    for label, question in QUESTIONS:
        print(f"\n{'='*60}")
        print(f"[{label}] {question}")
        print('='*60)

        r = httpx.post(f"{BASE}/generate", json={
            "question": question,
            "schema_name": "ecommerce",
            "dialect": "sqlite",
            "execute": True,   # run against sample data
        }, timeout=30)

        data = r.json()
        print(f"\nSQL:\n{data['sql']}")
        print(f"\nExplanation: {data['explanation']}")
        if data["warnings"]:
            print(f"Warnings: {', '.join(data['warnings'])}")
        if data["executed"]:
            print(f"\nResults ({data['row_count']} rows):")
            for row in data["results"][:5]:
                print(f"  {row}")

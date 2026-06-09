"""
Tests for the SQL query generator.
Run: pytest tests/ -v
"""
import pytest
import sys, os
sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from fastapi.testclient import TestClient
from app.main import app, validate_sql, execute_sql, create_sample_db

client = TestClient(app)


# ── Unit tests ─────────────────────────────────────────────────────────────────

class TestValidation:
    def test_select_passes(self):
        warnings = validate_sql("SELECT id, name FROM customers", "ecommerce")
        assert isinstance(warnings, list)

    def test_drop_blocked(self):
        from fastapi import HTTPException
        with pytest.raises(HTTPException) as exc:
            validate_sql("DROP TABLE customers", "ecommerce")
        assert "DROP" in str(exc.value.detail)

    def test_delete_blocked(self):
        from fastapi import HTTPException
        with pytest.raises(HTTPException):
            validate_sql("DELETE FROM customers WHERE id = 1", "ecommerce")

    def test_no_where_warns(self):
        warnings = validate_sql("SELECT id, name FROM customers", "ecommerce")
        assert any("WHERE" in w for w in warnings)

    def test_with_where_no_warn(self):
        warnings = validate_sql("SELECT id FROM customers WHERE country = 'NL'", "ecommerce")
        assert not any("WHERE" in w for w in warnings)


class TestSampleDB:
    def test_sample_db_has_customers(self):
        conn = create_sample_db()
        cur = conn.cursor()
        cur.execute("SELECT COUNT(*) FROM customers")
        count = cur.fetchone()[0]
        assert count == 5
        conn.close()

    def test_execute_simple_query(self):
        results, count = execute_sql("SELECT id, name FROM customers LIMIT 3")
        assert count == 3
        assert "name" in results[0]

    def test_execute_join_query(self):
        sql = """
            SELECT c.name, COUNT(o.id) as order_count
            FROM customers c
            LEFT JOIN orders o ON o.customer_id = c.id
            GROUP BY c.id, c.name
        """
        results, count = execute_sql(sql)
        assert count == 5  # all customers


class TestAPI:
    def test_health(self):
        assert client.get("/health").status_code == 200

    def test_list_schemas(self):
        r = client.get("/schemas")
        assert "ecommerce" in r.json()["schemas"]
        assert "analytics" in r.json()["schemas"]

    def test_empty_question_returns_400(self):
        r = client.post("/generate", json={"question": "", "schema_name": "ecommerce"})
        assert r.status_code == 400

    def test_invalid_schema_returns_400(self):
        r = client.post("/generate", json={"question": "show customers", "schema_name": "nonexistent"})
        assert r.status_code == 400

    @pytest.mark.integration
    def test_simple_question_generates_sql(self):
        r = client.post("/generate", json={
            "question": "Show all customers from the Netherlands",
            "schema_name": "ecommerce",
        })
        assert r.status_code == 200
        data = r.json()
        assert "SELECT" in data["sql"].upper()
        assert "customers" in data["sql"].lower()
        assert len(data["explanation"]) > 0

    @pytest.mark.integration
    def test_execute_returns_results(self):
        r = client.post("/generate", json={
            "question": "How many customers are there?",
            "schema_name": "ecommerce",
            "execute": True,
        })
        assert r.status_code == 200
        data = r.json()
        assert data["executed"] is True
        assert data["results"] is not None
        assert data["row_count"] >= 0

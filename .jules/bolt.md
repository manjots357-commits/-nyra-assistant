## 2024-10-12 - N+1 Query in Memory Search Candidates

**Learning:** Retrieving all active rows into Python to filter with regex is inefficient and doesn't scale well.

**Action:** Push filter computation to the database layer (SQLite `LIKE` clauses) as much as possible before pulling records back to memory for complex analysis.

import duckdb
con = duckdb.connect()
for statement in con.extract_statements(open("solution.sql").read()):
    result = con.execute(statement)
    if str(statement.type).endswith("SELECT"):
        print(statement.query.strip(), "\n", result.fetchdf(), "\n")

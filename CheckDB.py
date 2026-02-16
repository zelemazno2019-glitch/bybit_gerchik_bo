import sqlite3

db_name = "marketdata.sqlite"

try:
    conn = sqlite3.connect(db_name)
    cursor = conn.cursor()
    
    # 1. Получаем список таблиц
    cursor.execute("SELECT name FROM sqlite_master WHERE type='table';")
    tables = [t[0] for t in cursor.fetchall()]
    print(f"📦 Таблицы в базе: {tables}")
    
    # 2. Выводим структуру каждой таблицы
    for table in tables:
        print(f"\n--- Структура таблицы: {table} ---")
        cursor.execute(f"PRAGMA table_info({table});")
        columns = cursor.fetchall()
        for col in columns:
            # col[1] - имя колонки, col[2] - тип данных
            print(f"  ID: {col[0]} | Name: {col[1]:<15} | Type: {col[2]}")
            
    conn.close()
except Exception as e:
    print(f"❌ Ошибка: {e}")
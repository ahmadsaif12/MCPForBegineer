
import os
import sqlite3

# Store the DB next to this file, regardless of current working directory
DB_NAME = os.path.join(os.path.dirname(os.path.abspath(__file__)), "chat_history.db")


def get_connection():
    return sqlite3.connect(DB_NAME)


# Initialize database
def init_db():
    conn = get_connection()
    cursor = conn.cursor()

    cursor.execute("""
        CREATE TABLE IF NOT EXISTS chat_history (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            role TEXT NOT NULL,
            content TEXT NOT NULL
        )
    """)

    conn.commit()
    conn.close()


# Save message
def save_message(role, content):
    conn = get_connection()
    cursor = conn.cursor()

    cursor.execute("""
        INSERT INTO chat_history (role, content)
        VALUES (?, ?)
    """, (role, content))

    conn.commit()
    conn.close()


# Clear chat history
def clear_messages():
    conn = get_connection()
    cursor = conn.cursor()

    cursor.execute("DELETE FROM chat_history")

    conn.commit()
    conn.close()


# Get chat history
def get_messages():
    conn = get_connection()
    cursor = conn.cursor()

    cursor.execute("""
        SELECT role, content
        FROM chat_history
        ORDER BY id ASC
    """)

    rows = cursor.fetchall()
    conn.close()

    return [
        {"role": role, "content": content}
        for role, content in rows
    ]

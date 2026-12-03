
import os

from flask import Flask, render_template, request, jsonify
from openai import OpenAI
from dotenv import load_dotenv

from database import init_db, save_message, get_messages

load_dotenv()

app = Flask(__name__)

# Initialize database
init_db()

# OpenRouter API client
client = OpenAI(
    api_key=os.getenv("OPENAI_API_KEY"),
    base_url=os.getenv(
        "OPENAI_BASE_URL",
        "https://openrouter.ai/api/v1"
    )
)

MODEL = os.getenv("OPENAI_MODEL")


@app.route("/")
def home():
    return render_template("index.html")


@app.route("/api/history", methods=["GET"])
def history():
    return jsonify({"messages": get_messages()})


@app.route("/api/chat", methods=["POST"])
def chat():

    data = request.get_json(silent=True) or {}

    user_message = (data.get("message") or "").strip()

    if not user_message:
        return jsonify({
            "error": "Message cannot be empty."
        }), 400

    if not MODEL:
        return jsonify({
            "error": "OPENAI_MODEL is missing in .env"
        }), 500

    if not os.getenv("OPENAI_API_KEY"):
        return jsonify({
            "error": "OPENAI_API_KEY is missing in .env"
        }), 500

    # Prepare conversation
    messages = [
        {
            "role": "system",
            "content": "You are a helpful AI assistant."
        }
    ]

    messages.extend(get_messages())

    messages.append({
        "role": "user",
        "content": user_message
    })

    try:
        response = client.chat.completions.create(
            model=MODEL,
            messages=messages
        )

        answer = response.choices[0].message.content or ""
        answer = answer.strip()

        if not answer:
            raise ValueError("AI returned an empty response.")

        # Save only after successful API response
        save_message("user", user_message)
        save_message("assistant", answer)

        return jsonify({
            "assistant": answer
        })

    except Exception as e:

        app.logger.exception("OpenRouter API error")

        return jsonify({
            "error": str(e)
        }), 500


if __name__ == "__main__":
    app.run(
        debug=True,
        host="127.0.0.1",
        port=6001
    )

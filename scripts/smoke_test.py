"""Smoke test: one chat completion against Fireworks with model "auto"."""
import os
import sys
from pathlib import Path

from dotenv import load_dotenv
from openai import OpenAI

load_dotenv(Path(__file__).resolve().parent.parent / ".env")

key = os.getenv("FIREWORKS_API_KEY")
if not key:
    sys.exit("FIREWORKS_API_KEY is not set. Copy .env.example to .env and add your key.")

client = OpenAI(base_url="https://api.fireworks.ai/inference/v1", api_key=key)
resp = client.chat.completions.create(
    model="auto",
    messages=[{"role": "user", "content": "Reply with one short sentence confirming you are working."}],
    max_tokens=50,
)
print("reply:", resp.choices[0].message.content)
print("model:", resp.model)

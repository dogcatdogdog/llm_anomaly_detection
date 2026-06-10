import os
from typing import Any
from openai import OpenAI
from dotenv import load_dotenv

# 加载环境变量
load_dotenv(dotenv_path="config/.env")

class LLMClient:
    def __init__(self):
        self.api_key = os.getenv("API_KEY")
        self.base_url = os.getenv("BASE_URL")
        self.model = os.getenv("MODEL", "qwen-max")  # 默认使用 qwen-max
        self.client = OpenAI(
            api_key=self.api_key, 
            base_url=self.base_url
        )

    def call_llm(self, system: str, user: str, tools: list = None, tool_choice: Any = None):
        messages = [
            {"role": "system", "content": system},
            {"role": "user", "content": user}
        ]
        
        try:
            params = {
                "model": self.model,
                "messages": messages,
                "temperature": 0.2,
                "max_tokens": 2000
            }
            if tools:
                params["tools"] = tools
            if tool_choice:
                params["tool_choice"] = tool_choice

            res = self.client.chat.completions.create(**params)
            return res
        except Exception as e:
            raise Exception(f"LLM API Call Failed: {e}")

"""Local, read-only Gemini voice browser for Codex."""
import json
import os
import sys

from pathlib import Path
from credentials import credential_store, onboarding, setup
from tts import FILTERS, MODELS, get_voice_sample, library, receipt, status, synthesize
from voice_catalog import find_voices, SOURCE, SAMPLES


def tool(name, description, properties=None, required=(), *, read=True, network=False):
    schema = {"type": "object", "additionalProperties": False,
              "properties": properties or {}, "required": list(required)}
    return {"name": name, "description": description, "inputSchema": schema,
            "annotations": {"readOnlyHint": read, "openWorldHint": network, "destructiveHint": False}}


def string(limit):
    return {"type": "string", "maxLength": limit}


ID = {"type": "string", "pattern": "^[a-z0-9][a-z0-9_-]{7,79}$"}
TOOLS = [
    tool("list_voices", "本地检索 30 个预设和 Google 公开演示，返回试听页。", {"query": string(128)}),
    tool("voice_library", "只读查询 Google 扩展音色库。可按多项条件筛选和翻页。费用未知。",
         {**{k: {"type": "array", "items": string(128), "minItems": 1, "maxItems": 6}
             for k in FILTERS if k not in {"search", "page_token"}}, "search": string(128), "page_token": string(2048),
          "page_size": {"type": "integer", "minimum": 1, "maximum": 30}},
         read=False, network=True),
    tool("get_voice_sample", "读取已有 voice_ 自定义音色的官方 WAV 样本，费用未知。",
         {"voice_id": string(128)}, ["voice_id"], read=False, network=True),
    tool("tts_status", "本机检查认证来源、模型、费用和额度核实入口。"),
    tool("tts_setup", "在本机通过后台遮罩窗保存 API 密钥，或按 interaction_id 读取设置结果。",
         {"replace": {"type": "boolean"}, "interaction_id": string(32)}, read=False),
    tool("synthesize", "按稳定请求编号合成台词。仅在确认免费或已授权的赠金足够，或用户明确授权潜在自付时设置 billable_authorized；余额未知不等于免费。",
         {"text": string(8000), "voice": string(128), "style": string(500), "model": {"type": "string", "enum": list(MODELS)},
          "request_id": ID, "billable_authorized": {"type": "boolean", "default": False}},
         ["request_id", "text"], read=False, network=True),
    tool("tts_receipt", "本机读回请求结果并复核 WAV，绝不重发。", {"request_id": ID}, ["request_id"]),
]


def dispatch(name, args):
    schema = next(item["inputSchema"] for item in TOOLS if item["name"] == name)
    if not isinstance(args, dict) or set(args) - schema["properties"].keys() or set(schema["required"]) - args.keys():
        raise ValueError()
    for field, value in args.items():
        spec = schema["properties"][field]
        if type(value) is not {"string": str, "boolean": bool, "integer": int, "array": list}[spec["type"]]:
            raise ValueError()
        if isinstance(value, str) and len(value) > spec.get("maxLength", 128):
            raise ValueError()
    if name == "list_voices":
        return {"source": SOURCE, "samples": SAMPLES, "gallery": str(Path(__file__).with_name("voices.html")),
                "voices": find_voices(args.get("query", ""))}
    handlers = {"get_voice_sample": get_voice_sample, "tts_status": status, "tts_setup": onboarding, "voice_library": library,
                "synthesize": synthesize, "tts_receipt": receipt}
    return handlers[name](**args)


def serve():
    ready = False
    for line in sys.stdin.buffer:
        ident = None
        try:
            request = json.loads(line.decode("utf-8"))
            if not isinstance(request, dict) or request.get("jsonrpc") != "2.0":
                raise ValueError()
            ident = request.get("id")
            if ident is None:
                continue
            method = request.get("method")
            params = request.get("params", {})
            if not isinstance(params, dict):
                raise ValueError()
            if method == "initialize":
                ready = True
                version = params.get("protocolVersion")
                if version not in ("2024-11-05", "2025-03-26", "2025-06-18", "2025-11-25"):
                    version = "2025-11-25"
                result = {"protocolVersion": version, "capabilities": {"tools": {}},
                          "serverInfo": {"name": "gemini-tts", "version": "0.2.1"}}
            elif method == "ping":
                result = {}
            elif method == "tools/list" and ready:
                result = {"tools": TOOLS}
            elif method == "tools/call" and ready:
                try:
                    value = dispatch(params["name"], params.get("arguments", {}))
                    result = {"content": [{"type": "text", "text": json.dumps(value, ensure_ascii=False)}]}
                except Exception:
                    result = {"isError": True, "content": [{"type": "text", "text": "请核对参数和本机存储。已提交的合成请用原 request_id 查询回执，切勿换号重发。"}]}
            else:
                raise ValueError()
            reply = {"jsonrpc": "2.0", "id": ident, "result": result}
        except (ValueError, TypeError, KeyError):
            reply = {"jsonrpc": "2.0", "id": ident, "error": {"code": -32600, "message": "Invalid request"}}
        sys.stdout.buffer.write(json.dumps(reply, ensure_ascii=False).encode("utf-8") + b"\n")
        sys.stdout.buffer.flush()


if __name__ == "__main__":
    if sys.argv[1:] == ["--stdio"]:
        serve()
    elif sys.argv[1:] == ["setup", "--interactive"]:
        try:
            setup(credential_store())
        except Exception:
            sys.exit(1)
    elif sys.argv[1:] == ["setup"]:
        print(json.dumps(onboarding()))
    elif sys.argv[1:] == ["status"]:
        print(json.dumps(status()))
    else:
        print(json.dumps(dispatch("list_voices", {"query": " ".join(sys.argv[1:])}), ensure_ascii=True))

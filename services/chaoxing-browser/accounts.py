"""One durable shared browser identity; no credentials or browser data copied."""
from pathlib import Path
import json
import os
import re
import tempfile
import uuid


class Accounts:
    def __init__(self, data):
        self.data = Path(data)
        self.path = self.data / "shared-account.json"
        self.data.mkdir(parents=True, exist_ok=True)
        if not self.path.exists():
            self.save({"schema":1,"generation":uuid.uuid4().hex,"pending":None,"requests":{}})

    def load(self):
        try:
            value = json.loads(self.path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            raise ValueError("Shared account state is unreadable; preserve it instead of resetting accounts") from None
        if (not isinstance(value,dict) or value.get("schema") != 1
                or not re.fullmatch(r"[a-f0-9]{32}",str(value.get("generation","")))
                or not isinstance(value.get("requests"),dict)
                or (value.get("pending") is not None and value["pending"] not in value["requests"])):
            raise ValueError("Shared account state is invalid; no profile was changed")
        return value

    def save(self, value):
        fd, temporary = tempfile.mkstemp(prefix=".account-",dir=self.data)
        try:
            with os.fdopen(fd,"w",encoding="utf-8",newline="\n") as stream:
                json.dump(value,stream,ensure_ascii=False)
                stream.flush()
                os.fsync(stream.fileno())
            os.replace(temporary,self.path)
        finally:
            if Path(temporary).exists():
                Path(temporary).unlink()

    def generation(self):
        return self.load()["generation"]

    def profile(self, generation=None):
        generation = generation or self.generation()
        if not isinstance(generation,str) or not re.fullmatch(r"[a-f0-9]{32}",generation):
            raise ValueError("Invalid shared account generation")
        return self.data / "profiles" / ("shared-" + generation)

    def ready(self):
        value = self.load()
        if value["pending"]:
            raise ValueError("ACCOUNT_CHANGE_PENDING: retry the original logout/relogin request_id")
        return value["generation"]

    def begin(self, action, request_id):
        if action not in {"logout","relogin"} or not isinstance(request_id,str) or not re.fullmatch(r"[A-Za-z0-9_-]{8,128}",request_id):
            raise ValueError("logout/relogin requires a stable request_id of 8-128 letters, digits, underscore or hyphen")
        value = self.load()
        previous = value["requests"].get(request_id)
        if previous:
            if previous["action"] != action:
                raise ValueError("request_id already belongs to another account action")
            return previous
        if value["pending"]:
            raise ValueError("ACCOUNT_CHANGE_PENDING: reconcile the original request_id before another change")
        generation = uuid.uuid4().hex
        record = {"action":action,"old_generation":value["generation"],"generation":generation,"result":None}
        value["generation"],value["pending"] = generation,request_id
        value["requests"][request_id] = record
        self.save(value)  # Rotation and idempotency receipt are one atomic write.
        return record

    def finish(self, request_id, result):
        value = self.load()
        if value["pending"] != request_id:
            raise ValueError("Account action is not the pending transition")
        value["requests"][request_id]["result"] = result
        value["pending"] = None
        self.save(value)
        return result

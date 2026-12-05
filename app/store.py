"""JSON 文件持久化：当前剧目 + 当前试排会话。

演示规模下单文件 + 原子替换足够；写操作在进程内用锁串行化。
Docker Compose 会把命名卷挂载到 ``THEATER_DATA_DIR``，容器重建后数据保留。
"""

from __future__ import annotations

import json
import os
import threading
import uuid
from datetime import datetime
from pathlib import Path
from typing import Any, Optional

from .planner import parse_model


def now_iso() -> str:
    return datetime.now().replace(microsecond=0).isoformat()


class ValidationError(Exception):
    def __init__(self, errors: list[str]):
        super().__init__("; ".join(errors))
        self.errors = errors


class Store:
    def __init__(self, data_dir: str | Path, samples_dir: str | Path):
        self.data_dir = Path(data_dir)
        self.samples_dir = Path(samples_dir)
        self.data_dir.mkdir(parents=True, exist_ok=True)
        self.show_path = self.data_dir / "show.json"
        self.rehearsal_path = self.data_dir / "rehearsal.json"
        self.lock = threading.RLock()
        self._seed_if_needed()

    # -- 基础读写 -----------------------------------------------------------

    @staticmethod
    def _write_json(path: Path, payload: Any) -> None:
        tmp = path.with_name(path.name + f".tmp-{uuid.uuid4().hex[:8]}")
        tmp.write_text(
            json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8"
        )
        os.replace(tmp, path)

    @staticmethod
    def _read_json(path: Path) -> Any:
        return json.loads(path.read_text(encoding="utf-8"))

    def _seed_if_needed(self) -> None:
        if self.show_path.exists():
            return
        seed = self.samples_dir / "demo_solvable.json"
        if seed.exists():
            model = self._read_json(seed)
        else:  # 极端情况下的内置兜底
            model = {
                "name": "空白剧目",
                "first_scene_id": "s1",
                "actors": [{"id": "a1", "name": "演员甲"}],
                "opening": {"a1": "日常服"},
                "scenes": [
                    {
                        "id": "s1",
                        "name": "首场",
                        "requirements": [{"actor": "a1", "costume": "日常服"}],
                    }
                ],
                "edges": [],
            }
        self._write_json(
            self.show_path,
            {"model": model, "saved_at": now_iso(), "version": 1},
        )

    # -- 剧目 ---------------------------------------------------------------

    def get_show(self) -> dict[str, Any]:
        with self.lock:
            return self._read_json(self.show_path)

    def save_show(self, model: dict[str, Any]) -> dict[str, Any]:
        report = parse_model(model)
        if report.errors:
            raise ValidationError(report.errors)
        with self.lock:
            old = {}
            if self.show_path.exists():
                try:
                    old = self._read_json(self.show_path)
                except json.JSONDecodeError:
                    old = {}
            version = int(old.get("version", 0)) + 1
            wrapper = {
                "model": model,
                "saved_at": now_iso(),
                "version": version,
            }
            self._write_json(self.show_path, wrapper)
            return wrapper

    def list_samples(self) -> list[dict[str, str]]:
        items: list[dict[str, str]] = []
        if not self.samples_dir.exists():
            return items
        for path in sorted(self.samples_dir.glob("*.json")):
            try:
                data = self._read_json(path)
            except (json.JSONDecodeError, OSError):
                continue
            if isinstance(data, dict) and isinstance(data.get("actors"), list):
                items.append(
                    {
                        "key": path.stem,
                        "name": str(data.get("name", path.stem)),
                        "description": str(data.get("description", "")),
                    }
                )
        return items

    def get_sample(self, key: str) -> Optional[dict[str, Any]]:
        if not key or "/" in key or ".." in key or not key.replace("_", "").isalnum():
            return None
        path = self.samples_dir / f"{key}.json"
        if not path.exists():
            return None
        return self._read_json(path)

    # -- 试排会话 -----------------------------------------------------------

    def get_rehearsal(self) -> Optional[dict[str, Any]]:
        with self.lock:
            if not self.rehearsal_path.exists():
                return None
            try:
                return self._read_json(self.rehearsal_path)
            except json.JSONDecodeError:
                return None

    def save_rehearsal(self, session: dict[str, Any]) -> None:
        with self.lock:
            session["saved_at"] = now_iso()
            self._write_json(self.rehearsal_path, session)

    def clear_rehearsal(self) -> None:
        with self.lock:
            try:
                self.rehearsal_path.unlink()
            except FileNotFoundError:
                pass

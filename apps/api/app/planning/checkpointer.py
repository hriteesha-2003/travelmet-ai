"""The planning graph's checkpoints in MongoDB (§10.6, §11.1, T-121, ADR 0013).

LangGraph saves the graph's state after every step through a `BaseCheckpointSaver`;
a worker that crashed resumes from the last one (§13.3). This saver keeps them in
MongoDB on our async PyMongo client. It follows langgraph-checkpoint's InMemorySaver,
which tests/integration/test_checkpointer_mongodb.py compares it with:

- `checkpoints`: one document per checkpoint: the checkpoint with its channel values
  and its metadata, each as the serializer's (type, bytes). `parent_checkpoint_id`
  links a run's history; the newest checkpoint id is the latest (ids sort by time).
- `checkpoint_writes`: a step's pending writes, keyed by task and index. As in
  InMemorySaver, an ordinary write is kept once and a special one (error, interrupt)
  replaces the last.

Both expire 30 days after they were written. Only the worker reads them. A thread id
is a job's own id, and the job's owner was checked before it was queued.

The serializer revives only LangGraph's own types and the state models in
`STATE_TYPES` (a strict allowlist): anything else comes back as a plain dict.
"""

from collections.abc import AsyncIterator, Sequence
from datetime import timedelta
from random import random
from typing import Any

from langchain_core.runnables import RunnableConfig
from langgraph.checkpoint.base import (
    WRITES_IDX_MAP,
    BaseCheckpointSaver,
    ChannelVersions,
    Checkpoint,
    CheckpointMetadata,
    CheckpointTuple,
    get_checkpoint_id,
    get_checkpoint_metadata,
    writes_sort_key,
)
from langgraph.checkpoint.serde.base import SerializerProtocol
from langgraph.checkpoint.serde.jsonplus import JsonPlusSerializer
from pymongo import IndexModel, UpdateOne

from app.core.clock import Clock, system_clock
from app.core.db import Database, Document
from app.planning.state import STATE_TYPES

COLLECTION = "checkpoints"
WRITES_COLLECTION = "checkpoint_writes"
KEEP_FOR = timedelta(days=30)  # §10.6: checkpoints for a run are kept 30 days

_TTL = IndexModel(
    [("created_at", 1)], name="created_at_ttl", expireAfterSeconds=int(KEEP_FOR.total_seconds())
)
INDEXES: dict[str, list[IndexModel]] = {
    COLLECTION: [
        # Also serves "latest in a thread": newest id first.
        IndexModel(
            [("thread_id", 1), ("checkpoint_ns", 1), ("checkpoint_id", -1)],
            name="thread_checkpoint_unique",
            unique=True,
        ),
        _TTL,
    ],
    WRITES_COLLECTION: [
        IndexModel(
            [
                ("thread_id", 1),
                ("checkpoint_ns", 1),
                ("checkpoint_id", 1),
                ("task_id", 1),
                ("idx", 1),
            ],
            name="write_unique",
            unique=True,
        ),
        _TTL,
    ],
}


def state_serializer() -> JsonPlusSerializer:
    return JsonPlusSerializer(allowed_msgpack_modules=STATE_TYPES)


class MongoCheckpointer(BaseCheckpointSaver[str]):
    """Async only: the worker runs the graph with `ainvoke`. The sync methods are the
    base class's, which raise NotImplementedError."""

    def __init__(
        self,
        db: Database,
        *,
        clock: Clock = system_clock,
        serde: SerializerProtocol | None = None,
    ) -> None:
        super().__init__(serde=serde or state_serializer())
        self._checkpoints = db[COLLECTION]
        self._writes = db[WRITES_COLLECTION]
        self._clock = clock

    async def aget_tuple(self, config: RunnableConfig) -> CheckpointTuple | None:
        conf = config["configurable"]
        query: Document = {
            "thread_id": conf["thread_id"],
            "checkpoint_ns": conf.get("checkpoint_ns", ""),
        }
        if checkpoint_id := get_checkpoint_id(config):
            query["checkpoint_id"] = checkpoint_id
        doc = await self._checkpoints.find_one(query, sort=[("checkpoint_id", -1)])
        return None if doc is None else await self._tuple(doc, self._load(doc["metadata"]))

    async def alist(
        self,
        config: RunnableConfig | None,
        *,
        filter: dict[str, Any] | None = None,
        before: RunnableConfig | None = None,
        limit: int | None = None,
    ) -> AsyncIterator[CheckpointTuple]:
        query: Document = {}
        ids: Document = {}
        if config is not None:
            conf = config["configurable"]
            query["thread_id"] = conf["thread_id"]
            if (checkpoint_ns := conf.get("checkpoint_ns")) is not None:
                query["checkpoint_ns"] = checkpoint_ns
            if checkpoint_id := get_checkpoint_id(config):
                ids["$eq"] = checkpoint_id
        if before is not None and (before_id := get_checkpoint_id(before)):
            ids["$lt"] = before_id
        if ids:
            query["checkpoint_id"] = ids
        cursor = self._checkpoints.find(query).sort(
            [("thread_id", 1), ("checkpoint_ns", 1), ("checkpoint_id", -1)]
        )
        async for doc in cursor:
            # Metadata is matched after decoding, exactly as InMemorySaver does; a
            # thread holds a few dozen checkpoints at most.
            metadata = self._load(doc["metadata"])
            if filter and not all(metadata.get(k) == v for k, v in filter.items()):
                continue
            if limit is not None:
                if limit <= 0:
                    break
                limit -= 1
            yield await self._tuple(doc, metadata)

    async def aput(
        self,
        config: RunnableConfig,
        checkpoint: Checkpoint,
        metadata: CheckpointMetadata,
        new_versions: ChannelVersions,
    ) -> RunnableConfig:
        conf = config["configurable"]
        key = {
            "thread_id": conf["thread_id"],
            "checkpoint_ns": conf["checkpoint_ns"],
            "checkpoint_id": checkpoint["id"],
        }
        doc = {
            **key,
            "parent_checkpoint_id": conf.get("checkpoint_id"),
            "checkpoint": self._dump(checkpoint),
            "metadata": self._dump(get_checkpoint_metadata(config, metadata)),
            "created_at": self._clock(),
        }
        await self._checkpoints.replace_one(key, doc, upsert=True)
        return {"configurable": key}

    async def aput_writes(
        self,
        config: RunnableConfig,
        writes: Sequence[tuple[str, Any]],
        task_id: str,
        task_path: str = "",
    ) -> None:
        conf = config["configurable"]
        key = {
            "thread_id": conf["thread_id"],
            "checkpoint_ns": conf.get("checkpoint_ns", ""),
            "checkpoint_id": conf["checkpoint_id"],
            "task_id": task_id,
        }
        now = self._clock()
        ops = []
        for i, (channel, value) in enumerate(writes):
            idx = WRITES_IDX_MAP.get(channel, i)
            fields = {
                "channel": channel,
                "value": self._dump(value),
                "task_path": task_path,
                "created_at": now,
            }
            # A task that runs again repeats its ordinary writes: keep the first.
            update = {"$setOnInsert": fields} if idx >= 0 else {"$set": fields}
            ops.append(UpdateOne({**key, "idx": idx}, update, upsert=True))
        if ops:
            await self._writes.bulk_write(ops, ordered=True)

    async def adelete_thread(self, thread_id: str) -> None:
        await self._checkpoints.delete_many({"thread_id": thread_id})
        await self._writes.delete_many({"thread_id": thread_id})

    def get_next_version(self, current: str | None, channel: None) -> str:
        """InMemorySaver's string versions: a counter, then a random tiebreak."""
        if current is None:
            number = 0
        elif isinstance(current, int):
            number = current
        else:
            number = int(current.split(".")[0])
        return f"{number + 1:032}.{random():016}"

    async def _tuple(self, doc: Document, metadata: CheckpointMetadata) -> CheckpointTuple:
        ids = {
            "thread_id": doc["thread_id"],
            "checkpoint_ns": doc["checkpoint_ns"],
            "checkpoint_id": doc["checkpoint_id"],
        }
        writes = [w async for w in self._writes.find(ids)]
        writes.sort(key=lambda w: writes_sort_key(w["task_path"], w["task_id"], w["idx"]))
        parent = doc["parent_checkpoint_id"]
        return CheckpointTuple(
            config={"configurable": ids},
            checkpoint=self._load(doc["checkpoint"]),
            metadata=metadata,
            parent_config=({"configurable": {**ids, "checkpoint_id": parent}} if parent else None),
            pending_writes=[(w["task_id"], w["channel"], self._load(w["value"])) for w in writes],
        )

    def _dump(self, value: Any) -> Document:
        kind, data = self.serde.dumps_typed(value)
        return {"type": kind, "data": data}

    def _load(self, stored: Document) -> Any:
        return self.serde.loads_typed((stored["type"], stored["data"]))

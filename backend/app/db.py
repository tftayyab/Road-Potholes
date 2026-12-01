"""Database configuration.

MongoDB is the supported local, Docker and Colab deployment backend.
The SQLAlchemy/SQLite path remains available only for backwards-compatible tests.
"""
from __future__ import annotations

import os
import re
from copy import deepcopy
from typing import Any
from urllib.parse import urlparse

from sqlalchemy import create_engine, inspect as sa_inspect
from sqlalchemy.orm import DeclarativeBase, sessionmaker


class Base(DeclarativeBase):
    pass


MONGODB_URI = (os.getenv("MONGODB_URI") or os.getenv("MONGO_URI") or "").strip()
# Use local MongoDB by default. An explicit DATABASE_URL is retained only so the
# existing automated tests can select their isolated temporary SQLite database.
if not MONGODB_URI and not os.getenv("DATABASE_URL"):
    MONGODB_URI = "mongodb://localhost:27017"
IS_MONGODB = bool(MONGODB_URI)

if IS_MONGODB:
    try:
        from pymongo import MongoClient, ReturnDocument
        from pymongo.errors import DuplicateKeyError
    except ImportError as exc:  # pragma: no cover - exercised in deployment
        raise RuntimeError(
            "MongoDB is configured but PyMongo is not installed. Install backend/requirements.txt."
        ) from exc

    _parsed_uri = urlparse(MONGODB_URI)
    _uri_database = (_parsed_uri.path or "").strip("/").split("/", 1)[0]
    MONGODB_DATABASE = (os.getenv("MONGODB_DATABASE") or _uri_database or "smartroad_intelligence").strip()
    mongo_client = MongoClient(
        MONGODB_URI,
        tz_aware=True,
        serverSelectionTimeoutMS=int(os.getenv("MONGODB_SERVER_SELECTION_TIMEOUT_MS", "15000")),
        connectTimeoutMS=int(os.getenv("MONGODB_CONNECT_TIMEOUT_MS", "15000")),
        retryWrites=True,
    )
    mongo_database = mongo_client[MONGODB_DATABASE]
    engine = None

    def _default_value(column):
        default = column.default
        if default is None:
            return None
        value = default.arg
        if callable(value):
            try:
                return value()
            except TypeError:
                return None
        return deepcopy(value)

    def _primary_key(model):
        mapper = sa_inspect(model)
        if len(mapper.primary_key) != 1:
            raise RuntimeError(f"MongoDB adapter requires one primary key on {model.__name__}")
        return mapper.primary_key[0]

    def _collection(model):
        return mongo_database[model.__tablename__]

    def _apply_defaults(obj):
        mapper = sa_inspect(type(obj))
        for column in mapper.columns:
            key = column.key
            try:
                current = getattr(obj, key)
            except AttributeError:
                current = None
            if current is None and column.default is not None:
                value = _default_value(column)
                if value is not None:
                    setattr(obj, key, value)

    def _serialize(obj):
        mapper = sa_inspect(type(obj))
        _apply_defaults(obj)
        pk_column = _primary_key(type(obj))
        pk_value = getattr(obj, pk_column.key)
        document = {column.key: getattr(obj, column.key, None) for column in mapper.columns}
        document.pop(pk_column.key, None)
        document["_id"] = pk_value
        return document

    def initialize_mongodb():
        """Verify MongoDB and build indexes for every mapped collection."""
        mongo_client.admin.command("ping")
        for mapper in Base.registry.mappers:
            model = mapper.class_
            collection = _collection(model)
            for column in mapper.columns:
                if column.primary_key:
                    continue
                if column.unique:
                    collection.create_index(column.key, unique=True, name=f"uq_{column.key}")
                elif column.index:
                    collection.create_index(column.key, name=f"ix_{column.key}")
            pk = _primary_key(model)
            if getattr(pk.type, "python_type", None) is int:
                counter_key = f"{model.__tablename__}:id"
                greatest = collection.find_one({"_id": {"$type": "number"}}, sort=[("_id", -1)])
                if greatest and isinstance(greatest.get("_id"), int):
                    mongo_database["_counters"].update_one(
                        {"_id": counter_key}, {"$max": {"sequence": greatest["_id"]}}, upsert=True
                    )
        return {"database": MONGODB_DATABASE, "backend": "MongoDB"}

    def _next_integer_id(model):
        counter_key = f"{model.__tablename__}:id"
        counter = mongo_database["_counters"].find_one_and_update(
            {"_id": counter_key}, {"$inc": {"sequence": 1}},
            upsert=True, return_document=ReturnDocument.AFTER,
        )
        return int(counter["sequence"])

    def _sql_value(value):
        """Unwrap SQLAlchemy literal elements used by the small query compatibility layer."""
        if hasattr(value, "value"):
            return value.value
        name = type(value).__name__
        if name == "True_":
            return True
        if name == "False_":
            return False
        if name == "Null":
            return None
        return value

    def _mongo_condition(expression):
        """Translate the SQLAlchemy predicates used by the application into Mongo filters."""
        from sqlalchemy.sql.elements import BooleanClauseList, BinaryExpression

        if isinstance(expression, BooleanClauseList):
            pieces = [_mongo_condition(item) for item in expression.clauses]
            operator_name = getattr(expression.operator, "__name__", "and_")
            return {"$or" if operator_name == "or_" else "$and": pieces}

        if not isinstance(expression, BinaryExpression):
            raise NotImplementedError(f"Unsupported MongoDB filter expression: {expression!r}")

        left = expression.left
        right = _sql_value(expression.right)
        field = getattr(left, "key", None) or getattr(left, "name", None)
        if not field:
            raise NotImplementedError(f"Unsupported MongoDB filter column: {left!r}")
        operator_name = getattr(expression.operator, "__name__", "")

        if operator_name in {"eq", "is_"}:
            return {field: right}
        if operator_name in {"ne", "is_not"}:
            return {field: {"$ne": right}}
        if operator_name == "gt":
            return {field: {"$gt": right}}
        if operator_name == "ge":
            return {field: {"$gte": right}}
        if operator_name == "lt":
            return {field: {"$lt": right}}
        if operator_name == "le":
            return {field: {"$lte": right}}
        if operator_name == "in_op":
            return {field: {"$in": list(right)}}
        if operator_name == "not_in_op":
            return {field: {"$nin": list(right)}}
        if operator_name in {"like_op", "ilike_op"}:
            pattern = str(right)
            regex = re.escape(pattern).replace(r"%", ".*").replace(r"_", ".")
            result = {field: {"$regex": f"^{regex}$"}}
            if operator_name == "ilike_op":
                result[field]["$options"] = "i"
            return result
        raise NotImplementedError(f"Unsupported MongoDB comparison operator: {operator_name}")

    class MongoQuery:
        def __init__(self, session: "MongoSession", model):
            self.session = session
            self.model = model
            self.conditions = []
            self.sort_spec = []
            self.max_results = None

        def filter(self, *conditions):
            self.conditions.extend(conditions)
            return self

        def order_by(self, *columns):
            from sqlalchemy.sql.elements import UnaryExpression
            for expression in columns:
                direction = 1
                column = expression
                if isinstance(expression, UnaryExpression):
                    column = expression.element
                    if getattr(expression.modifier, "__name__", "") == "desc_op":
                        direction = -1
                field = getattr(column, "key", None) or getattr(column, "name", None)
                if not field:
                    raise NotImplementedError(f"Unsupported MongoDB sort expression: {expression!r}")
                self.sort_spec.append((field, direction))
            return self

        def limit(self, amount: int):
            self.max_results = max(0, int(amount))
            return self

        def _selector(self):
            if not self.conditions:
                return {}
            conditions = [_mongo_condition(item) for item in self.conditions]
            if len(conditions) == 1:
                return conditions[0]
            return {"$and": conditions}

        def _documents(self):
            cursor = _collection(self.model).find(self._selector())
            if self.sort_spec:
                cursor = cursor.sort(self.sort_spec)
            if self.max_results is not None:
                cursor = cursor.limit(self.max_results)
            return cursor

        def all(self):
            results = []
            for document in self._documents():
                item = self.session._hydrate(self.model, document)
                if item is not None:  # A row may be marked for deletion in this unit of work.
                    results.append(item)
            return results

        def first(self):
            cursor = self._documents().limit(1)
            document = next(iter(cursor), None)
            return self.session._hydrate(self.model, document) if document else None

        def count(self):
            return int(_collection(self.model).count_documents(self._selector()))

    class MongoSession:
        """Small synchronous unit-of-work adapter used by the existing FastAPI routes."""
        def __init__(self):
            self._tracked = {}
            self._original = {}
            self._deleted = set()
            self._new = set()
            # Mongo writes happen during flush so later queries can see generated IDs.
            # Keep pre-flush documents until commit so rollback can restore the unit of work.
            self._transaction_original = {}
            self._closed = False

        def __enter__(self):
            return self

        def __exit__(self, exc_type, exc_value, traceback):
            self.close()
            return False

        def _identity(self, obj):
            pk = _primary_key(type(obj))
            return type(obj), getattr(obj, pk.key)

        def _hydrate(self, model, document):
            pk = _primary_key(model)
            identifier = document.get("_id")
            identity = (model, identifier)
            if identity in self._deleted:
                return None
            if identity in self._tracked:
                return self._tracked[identity]
            values = dict(document)
            values.pop("_id", None)
            values[pk.key] = identifier
            obj = model(**values)
            _apply_defaults(obj)
            self._tracked[identity] = obj
            self._original[identity] = deepcopy(document)
            return obj

        def query(self, model):
            if not hasattr(model, "__tablename__"):
                raise NotImplementedError("MongoDB queries must select one mapped model")
            return MongoQuery(self, model)

        def get(self, model, identifier):
            identity = (model, identifier)
            if identity in self._deleted:
                return None
            if identity in self._tracked:
                return self._tracked[identity]
            document = _collection(model).find_one({"_id": identifier})
            return self._hydrate(model, document) if document else None

        def add(self, obj):
            model = type(obj)
            _apply_defaults(obj)
            pk = _primary_key(model)
            identifier = getattr(obj, pk.key, None)
            if identifier is None and getattr(pk.type, "python_type", None) is int:
                identifier = _next_integer_id(model)
                setattr(obj, pk.key, identifier)
            if identifier is None:
                raise ValueError(f"{model.__name__}.{pk.key} must be provided before saving to MongoDB")
            identity = (model, identifier)
            self._tracked[identity] = obj
            self._new.add(identity)
            self._deleted.discard(identity)
            return obj

        def add_all(self, objects):
            for obj in objects:
                self.add(obj)

        def delete(self, obj):
            identity = self._identity(obj)
            self._deleted.add(identity)
            self._tracked.pop(identity, None)
            self._new.discard(identity)

        def _remember_before_write(self, identity, collection):
            if identity not in self._transaction_original:
                model, identifier = identity
                previous = collection.find_one({"_id": identifier})
                self._transaction_original[identity] = deepcopy(previous) if previous else None

        def flush(self):
            for identity in list(self._deleted):
                model, identifier = identity
                collection = _collection(model)
                self._remember_before_write(identity, collection)
                collection.delete_one({"_id": identifier})
                self._original.pop(identity, None)
            self._deleted.clear()

            for identity, obj in list(self._tracked.items()):
                model, identifier = identity
                document = _serialize(obj)
                original = self._original.get(identity)
                is_new = identity in self._new or original is None
                if is_new or document != original:
                    collection = _collection(model)
                    self._remember_before_write(identity, collection)
                    collection.replace_one({"_id": document["_id"]}, document, upsert=True)
                    self._original[identity] = deepcopy(document)
            self._new.clear()

        def commit(self):
            self.flush()
            self._transaction_original.clear()

        def refresh(self, obj):
            model = type(obj)
            pk = _primary_key(model)
            identifier = getattr(obj, pk.key)
            document = _collection(model).find_one({"_id": identifier})
            if not document:
                raise LookupError(f"{model.__name__} {identifier!r} no longer exists in MongoDB")
            values = dict(document)
            values.pop("_id", None)
            values[pk.key] = identifier
            for column in sa_inspect(model).columns:
                setattr(obj, column.key, values.get(column.key))
            identity = (model, identifier)
            self._tracked[identity] = obj
            self._original[identity] = deepcopy(document)
            return obj

        def rollback(self):
            # Restore the database state captured before the first write in this unit of work.
            # This emulates the rollback behavior expected by the existing request handlers.
            for identity, previous in reversed(list(self._transaction_original.items())):
                model, identifier = identity
                collection = _collection(model)
                if previous is None:
                    collection.delete_one({"_id": identifier})
                else:
                    collection.replace_one({"_id": identifier}, previous, upsert=True)
            self._transaction_original.clear()
            self._tracked.clear()
            self._original.clear()
            self._deleted.clear()
            self._new.clear()

        def close(self):
            if self._transaction_original or self._deleted or self._new:
                self.rollback()
            self._tracked.clear()
            self._original.clear()
            self._deleted.clear()
            self._new.clear()
            self._closed = True

    def SessionLocal():
        return MongoSession()

else:
    from sqlalchemy.orm import sessionmaker

    DATABASE_URL = (os.getenv("DATABASE_URL") or "sqlite:///./smartroad.db").strip()
    if not DATABASE_URL.startswith("sqlite:"):
        raise RuntimeError(
            "MongoDB is the supported application database. Set MONGODB_URI. "
            "The SQLite compatibility path is retained only for automated tests."
        )
    _connect_args = {"check_same_thread": False}
    engine = create_engine(DATABASE_URL, connect_args=_connect_args, pool_pre_ping=True)
    SessionLocal = sessionmaker(bind=engine, autoflush=False, autocommit=False, expire_on_commit=False)

    def initialize_mongodb():
        raise RuntimeError("MongoDB is not configured. Set MONGODB_URI to use MongoDB.")


def get_db():
    db = SessionLocal()
    try:
        yield db
    finally:
        db.close()

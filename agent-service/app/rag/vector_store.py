import json

from pymilvus import DataType, MilvusClient


class VectorStore:
    def __init__(self, settings):
        self.name = settings.milvus_collection
        self.dimension = settings.embedding_dimension
        self.client = MilvusClient(uri=settings.milvus_uri, timeout=10)

    def initialize(self, *, create=True):
        if self.client.has_collection(self.name):
            fields = self.client.describe_collection(self.name)["fields"]
            vector = next(field for field in fields if field["name"] == "vector")
            if int(vector["params"]["dim"]) != self.dimension:
                raise ValueError(
                    f"collection {self.name} 的向量维度与 EMBEDDING_DIMENSION={self.dimension} "
                    "不一致；更换模型后请设置新的 MILVUS_COLLECTION 并重跑 index_knowledge"
                )
            self.client.load_collection(self.name)
            return
        if not create:
            raise ValueError(f"Milvus 索引 {self.name} 不存在，请先导入获得授权的知识资料")
        schema = self.client.create_schema(auto_id=False, enable_dynamic_field=False)
        schema.add_field("id", DataType.VARCHAR, is_primary=True, max_length=64)
        for name in ("parent_id", "source_id", "revision_id"):
            schema.add_field(name, DataType.VARCHAR, max_length=64)
        schema.add_field("vector", DataType.FLOAT_VECTOR, dim=self.dimension)
        index = self.client.prepare_index_params()
        index.add_index(
            field_name="vector",
            index_type="HNSW",
            metric_type="COSINE",
            params={"M": 16, "efConstruction": 128},
        )
        self.client.create_collection(
            collection_name=self.name,
            schema=schema,
            index_params=index,
            consistency_level="Strong",
        )

    def upsert(self, rows):
        for start in range(0, len(rows), 64):
            self.client.upsert(self.name, data=rows[start : start + 64])
        self.client.flush(self.name)

    def search(self, vector, revisions, limit=30, parent_ids=None):
        if not revisions:
            return []
        expression = "revision_id in " + json.dumps(revisions)
        if parent_ids is not None:
            expression += " and parent_id in " + json.dumps(parent_ids)
        return self.client.search(
            self.name,
            data=[vector],
            filter=expression,
            limit=limit,
            output_fields=["parent_id", "revision_id"],
            search_params={"metric_type": "COSINE", "params": {"ef": 96}},
            consistency_level="Strong",
        )[0]

    def count(self, revision=None):
        expression = "revision_id == " + json.dumps(revision) if revision else ""
        result = self.client.query(
            self.name,
            filter=expression,
            output_fields=["count(*)"],
            consistency_level="Strong",
        )
        return result[0]["count(*)"]

    def close(self):
        self.client.close()

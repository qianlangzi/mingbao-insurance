import io

import urllib3
from minio import Minio
from minio.error import S3Error


class ObjectStore:
    def __init__(self, settings):
        self.bucket = settings.minio_bucket
        self.pool = urllib3.PoolManager(timeout=urllib3.Timeout(connect=3, read=20), retries=1)
        self.client = Minio(
            settings.minio_endpoint,
            access_key=settings.minio_access_key,
            secret_key=settings.minio_secret_key,
            secure=settings.minio_secure,
            http_client=self.pool,
        )

    def initialize(self):
        if not self.client.bucket_exists(self.bucket):
            try:
                self.client.make_bucket(self.bucket)
            except S3Error as exc:
                if exc.code not in ("BucketAlreadyOwnedByYou", "BucketAlreadyExists"):
                    raise

    def put(self, key, content, mime):
        self.client.put_object(
            self.bucket, key, io.BytesIO(content), len(content), content_type=mime
        )
        return key

    def read(self, key):
        response = self.client.get_object(self.bucket, key)
        try:
            return response.read()
        finally:
            response.close()
            response.release_conn()

    def remove(self, key):
        self.client.remove_object(self.bucket, key)

    def check(self):
        return self.client.bucket_exists(self.bucket)

    def close(self):
        self.pool.clear()

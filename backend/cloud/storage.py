"""Immutable private object keys; credentials and object keys never reach clients."""
from functools import cached_property


class ObjectStore:
    def __init__(self, settings):
        self.settings = settings

    @cached_property
    def client(self):
        import boto3
        from botocore.config import Config
        s = self.settings
        return boto3.client("s3", endpoint_url=s.s3_endpoint, region_name=s.s3_region,
            aws_access_key_id=s.s3_access_key, aws_secret_access_key=s.s3_secret_key,
            config=Config(signature_version="s3v4", s3={"addressing_style": "virtual"},
                          connect_timeout=5, read_timeout=30, retries={"max_attempts": 2}))

    def put(self, key, content, content_type):
        self.client.put_object(Bucket=self.settings.s3_bucket, Key=key, Body=content, ContentType=content_type)

    def get(self, key, limit):
        response = self.client.get_object(Bucket=self.settings.s3_bucket, Key=key)
        body = response["Body"]
        try:
            if response.get("ContentLength", 0) > limit:
                raise ValueError("Asset exceeds storage size limit")
            content = body.read(limit + 1)
            if len(content) > limit:
                raise ValueError("Asset exceeds storage size limit")
            return content
        finally:
            body.close()

    def check(self):
        self.client.head_bucket(Bucket=self.settings.s3_bucket)

    def objects(self, prefix):
        paginator = self.client.get_paginator("list_objects_v2")
        for page in paginator.paginate(Bucket=self.settings.s3_bucket, Prefix=prefix):
            yield from page.get("Contents", [])

    def delete_keys(self, keys):
        keys = list(keys)
        for offset in range(0, len(keys), 1000):
            response = self.client.delete_objects(Bucket=self.settings.s3_bucket,
                Delete={"Objects": [{"Key": key} for key in keys[offset:offset + 1000]], "Quiet": True})
            if response.get("Errors"):
                raise RuntimeError("Some private objects could not be deleted; rerun after checking storage access")

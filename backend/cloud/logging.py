"""Keep legacy provider diagnostics out of public-hosting logs."""
import logging


class PrivateLogFilter(logging.Filter):
    def filter(self, record):
        # These modules predate public hosting and may include prompts, local
        # paths, signed image URLs or provider exception bodies in diagnostics.
        # cloud.worker/web emit only operation identifiers and exception types.
        if record.name.startswith(("comic_generator", "services.", "openai.", "httpx", "httpcore",
                                   "google.", "authlib.", "botocore", "boto3", "s3transfer")):
            return False
        return True

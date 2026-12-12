"""One private, bounded, restartable upload slot for the single hosted worker."""
import hashlib
import re
import tempfile
import threading
import time

from flask import jsonify, request, session
from werkzeug.exceptions import BadRequest, RequestEntityTooLarge

import episode_bundle

CHUNK = 1024 * 1024
IDLE_SECONDS = 300


class BundleUpload:
    def __init__(self):
        self.lock = threading.Lock()
        self.stream = None
        self.key = None
        self.updated = 0
        self.receipt = None
        self.offset = 0
        self.chunk_digests = {}

    def clear(self):
        if self.stream is not None:
            self.stream.close()
        self.stream = self.key = self.receipt = None
        self.offset = 0
        self.chunk_digests = {}

    def receive(self):
        digest = request.headers.get('X-Upload-SHA256', '')
        total = request.headers.get('X-Upload-Size', type=int)
        offset = request.headers.get('X-Upload-Offset', type=int)
        if (request.mimetype != 'application/octet-stream' or not re.fullmatch('[a-f0-9]{64}', digest)
                or total is None or not 0 < total <= episode_bundle.MAX_ARCHIVE
                or offset is None or not 0 <= offset < total or offset % CHUNK):
            raise BadRequest('Send a ZIP up to 100 MB with its SHA-256, size and aligned offset.')
        expected = min(CHUNK, total - offset)
        if request.content_length is not None and request.content_length > CHUNK:
            raise RequestEntityTooLarge()
        data = request.stream.read(expected + 1)
        if len(data) != expected:
            raise BadRequest('Wrong chunk length. Retry this offset.')
        # A fresh admin login rotates CSRF; never use a client-supplied path or owner.
        part_digest = hashlib.sha256(data).digest()
        key = (session['csrf'], digest, total)
        with self.lock:
            if time.monotonic() - self.updated > IDLE_SECONDS:
                self.clear()
            if key != self.key:
                if self.stream is not None and self.key[0] != key[0]:
                    return jsonify(error='Another admin is uploading.', nextOffset=0), 409
                if offset:
                    return jsonify(error='Restart this upload.', nextOffset=0), 409
                self.clear()
                self.stream = tempfile.TemporaryFile(mode='w+b')
                self.key = key
            if self.receipt is not None:
                if self.chunk_digests.get(offset) != part_digest:
                    return jsonify(error='Chunk differs from completed upload.', nextOffset=total), 409
                return jsonify(self.receipt)
            if offset > self.offset:
                return jsonify(error='Send the next chunk in order.', nextOffset=self.offset), 409
            try:
                if offset < self.offset:
                    if self.chunk_digests.get(offset) != part_digest:
                        return jsonify(error='Chunk differs from previous upload.', nextOffset=self.offset), 409
                else:
                    self.stream.write(data)
                    self.chunk_digests[offset] = part_digest
                    self.offset += len(data)
                self.updated = time.monotonic()
                if self.offset < total:
                    return jsonify(nextOffset=self.offset, complete=False)
                self.stream.seek(0)
                if hashlib.file_digest(self.stream, 'sha256').hexdigest() != digest:
                    raise BadRequest('ZIP digest mismatch. Restart this upload.')
                self.stream.seek(0)
                result = episode_bundle.import_bundle(self.stream)
                self.stream.close()
                self.stream = None
                self.receipt = dict(nextOffset=total, complete=True, title=result['title'],
                                    pageCount=result['pageCount'])
                return jsonify(self.receipt)
            except Exception:
                self.clear()
                raise

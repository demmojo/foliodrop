"""In-memory adapters used for local development and tests.

When no cloud configuration is present (no ``GCP_UPLOAD_BUCKET`` /
``CLOUD_TASKS_QUEUE``), the API wires these in so the whole pipeline runs on a
laptop with no external services.
"""
import asyncio
from typing import List, AsyncGenerator, Optional
from backend.core.ports import IDatabase, IBlobStorage, ITaskQueue, IEventPublisher, IProgressSubscriber

class FakeDatabase(IDatabase):
    def __init__(self):
        self.sessions = {}
        self.results = {}
        self.jobs = {}
        self.blob_index = {}
        self.quotas = {"default": {"used": 0.0, "limit": 50.0}}
        
    def save_session(self, session_id: str, data: dict):
        self.sessions[session_id] = data
        
    def get_session(self, session_id: str) -> dict:
        return self.sessions.get(session_id, {})
        
    def save_processing_result(self, session_id: str, result: dict):
        if session_id not in self.results:
            self.results[session_id] = []
        self.results[session_id].append(result)
        
    def get_processing_results(self, session_id: str) -> List[dict]:
        return self.results.get(session_id, [])

    def save_job(self, job_id: str, session_id: str, status: str, idempotency_key: str, result: dict = None, error: str = None, agency_id: str = None):
        if job_id not in self.jobs:
            self.jobs[job_id] = {"id": job_id, "session_id": session_id, "idempotency_key": idempotency_key}
        self.jobs[job_id]["status"] = status
        if agency_id is not None:
            self.jobs[job_id]["agency_id"] = agency_id
        if result is not None:
            self.jobs[job_id]["result"] = result
            resolved_agency = agency_id or result.get("agency_id")
            if resolved_agency:
                for path in (result.get("blob_path"), result.get("thumb_blob_path"), result.get("original_blob_path")):
                    if path:
                        self.blob_index[path] = resolved_agency
        if error is not None:
            self.jobs[job_id]["error"] = error

    def get_job(self, job_id: str) -> dict:
        return self.jobs.get(job_id)

    def get_job_by_idempotency_key(self, idempotency_key: str) -> dict:
        for job in self.jobs.values():
            if job.get("idempotency_key") == idempotency_key:
                return job
        return None

    def get_active_jobs(self, session_id: str) -> List[dict]:
        return [job for job in self.jobs.values() if job.get("session_id") == session_id]

    def get_jobs(self, job_ids: List[str]) -> List[dict]:
        return [self.jobs[jid] for jid in job_ids if jid in self.jobs]

    def is_blob_path_owned_by_agency(self, blob_path: str, agency_id: str) -> bool:
        if blob_path.startswith(f"style_profiles/{agency_id}/") or blob_path.startswith(f"training_pairs/{agency_id}/"):
            return True
        if self.blob_index.get(blob_path) == agency_id:
            return True
        for job in self.jobs.values():
            result = job.get("result") or {}
            job_agency = job.get("agency_id") or result.get("agency_id")
            if job_agency != agency_id:
                continue
            if blob_path in {
                result.get("blob_path"),
                result.get("thumb_blob_path"),
                result.get("original_blob_path"),
            }:
                return True
        return False

    def get_cached_group(self, group_hash: str) -> Optional[dict]:
        if not hasattr(self, 'group_cache'):
            self.group_cache = {}
        return self.group_cache.get(group_hash)

    def save_cached_group(self, group_hash: str, result: dict):
        if not hasattr(self, 'group_cache'):
            self.group_cache = {}
        self.group_cache[group_hash] = result

    def get_agency_quota(self, agency_id: str) -> dict:
        return self.quotas.get(agency_id, {"used": 0.0, "limit": 50.0})

    def increment_quota_usage(self, agency_id: str, amount: float) -> bool:
        quota = self.quotas.setdefault(agency_id, {"used": 0.0, "limit": 50.0})
        if quota["limit"] == 3000:
            quota["limit"] = 50.0
            quota["used"] = 0.0
        if quota["used"] + amount > quota["limit"]:
            return False
        quota["used"] += amount
        return True

    def save_style_image(self, agency_id: str, blob_path: str) -> List[str]:
        if not hasattr(self, 'style_images'):
            self.style_images = {}
        images = self.style_images.setdefault(agency_id, [])
        import uuid, time
        profile_id = uuid.uuid4().hex
        images.append({"id": profile_id, "blob_path": blob_path, "created_at": time.time() * 1000})
        return []

    def get_style_images(self, agency_id: str, limit: int = 2) -> List[str]:
        if not hasattr(self, 'style_images'):
            return []
        images = sorted(self.style_images.get(agency_id, []), key=lambda x: x["created_at"], reverse=True)
        return [img["blob_path"] for img in images][:limit]

    def get_style_profiles(self, agency_id: str) -> List[dict]:
        if not hasattr(self, 'style_images'):
            return []
        return self.style_images.get(agency_id, [])

    def delete_style_profile(self, agency_id: str, profile_id: str) -> Optional[str]:
        if not hasattr(self, 'style_images'):
            return None
        images = self.style_images.get(agency_id, [])
        for i, img in enumerate(images):
            if img["id"] == profile_id:
                blob_path = img["blob_path"]
                del images[i]
                return blob_path
        return None

    def save_training_pair(self, agency_id: str, bracket_paths: List[str], final_path: str) -> None:
        if not hasattr(self, 'training_pairs'):
            self.training_pairs = {}
        pairs = self.training_pairs.setdefault(agency_id, [])
        import time
        pairs.append({"bracket_paths": bracket_paths, "final_path": final_path, "created_at": time.time()})

    def get_recent_training_pairs(self, agency_id: str, limit: int = 2) -> List[dict]:
        if not hasattr(self, 'training_pairs'):
            return []
        pairs = sorted(self.training_pairs.get(agency_id, []), key=lambda x: x["created_at"], reverse=True)
        return pairs[:limit]

    def check_session_code_availability(self, code: str) -> bool:
        if code in self.sessions:
            active_jobs = [j for j in self.jobs.values() if j.get("session_id") == code and j.get("status") in ["PENDING", "PROCESSING"]]
            if active_jobs:
                return False
                
            created_at = self.sessions[code].get("created_at")
            if created_at:
                from datetime import datetime, timezone, timedelta
                if datetime.now(timezone.utc) - created_at < timedelta(hours=24):
                    return False
        return True

    def reserve_session_code(self, code: str) -> bool:
        from datetime import datetime, timezone
        
        # Cleanup old jobs
        jobs_to_delete = [jid for jid, j in self.jobs.items() if j.get("session_id") == code]
        for jid in jobs_to_delete:
            del self.jobs[jid]
            
        # Cleanup old results
        if hasattr(self, 'results') and code in self.results:
            del self.results[code]
            
        self.sessions[code] = {
            "created_at": datetime.now(timezone.utc),
            "reserved": True
        }
        return True

class FakeBlobStorage(IBlobStorage):
    def generate_upload_urls(self, session_id: str, files: List[str]) -> List[dict]:
        return [{"file": f, "url": f"https://fake-upload/{f}", "path": f"{session_id}/{f}"} for f in files]
        
    def download_blobs(self, session_id: str, files: List[str]) -> List[bytes]:
        # Return a fake 10x10 black JPEG for testing
        fake_jpg = b'\xff\xd8\xff\xe0\x00\x10JFIF\x00\x01\x01\x01\x00H\x00H\x00\x00\xff\xdb\x00C\x00\x08\x06\x06\x07\x06\x05\x08\x07\x07\x07\t\t\x08\n\x0c\x14\r\x0c\x0b\x0b\x0c\x19\x12\x13\x0f\x14\x1d\x1a\x1f\x1e\x1d\x1a\x1c\x1c $.\' ",#\x1c\x1c(7),01444\x1f\'9=82<.342\xff\xdb\x00C\x01\t\t\t\x0c\x0b\x0c\x18\r\r\x182!\x1c!22222222222222222222222222222222222222222222222222\xff\xc0\x00\x11\x08\x00\n\x00\n\x03\x01"\x00\x02\x11\x01\x03\x11\x01\xff\xc4\x00\x1f\x00\x00\x01\x05\x01\x01\x01\x01\x01\x01\x00\x00\x00\x00\x00\x00\x00\x00\x01\x02\x03\x04\x05\x06\x07\x08\t\n\x0b\xff\xc4\x00\xb5\x10\x00\x02\x01\x03\x03\x02\x04\x03\x05\x05\x04\x04\x00\x00\x01}\x01\x02\x03\x00\x04\x11\x05\x12!1A\x06\x13Qa\x07"q\x142\x81\x91\xa1\x08#B\xb1\xc1\x15R\xd1\xf0$3br\x82\t\n\x16\x17\x18\x19\x1a%&\'()*456789:CDEFGHIJSTUVWXYZcdefghijstuvwxyz\x83\x84\x85\x86\x87\x88\x89\x8a\x92\x93\x94\x95\x96\x97\x98\x99\x9a\xa2\xa3\xa4\xa5\xa6\xa7\xa8\xa9\xaa\xb2\xb3\xb4\xb5\xb6\xb7\xb8\xb9\xba\xc2\xc3\xc4\xc5\xc6\xc7\xc8\xc9\xca\xd2\xd3\xd4\xd5\xd6\xd7\xd8\xd9\xda\xe1\xe2\xe3\xe4\xe5\xe6\xe7\xe8\xe9\xea\xf1\xf2\xf3\xf4\xf5\xf6\xf7\xf8\xf9\xfa\xff\xc4\x00\x1f\x01\x00\x03\x01\x01\x01\x01\x01\x01\x01\x01\x01\x00\x00\x00\x00\x00\x00\x01\x02\x03\x04\x05\x06\x07\x08\t\n\x0b\xff\xc4\x00\xb5\x11\x00\x02\x01\x02\x04\x04\x03\x04\x07\x05\x04\x04\x00\x01\x02w\x00\x01\x02\x03\x11\x04\x05!1\x06\x12AQ\x07aq\x13"2\x81\x08\x14B\x91\xa1\xb1\xc1\t#3R\xf0\x15br\xd1\n\x16$4\xe1%\xf1\x17\x18\x19\x1a&\'()*56789:CDEFGHIJSTUVWXYZcdefghijstuvwxyz\x82\x83\x84\x85\x86\x87\x88\x89\x8a\x92\x93\x94\x95\x96\x97\x98\x99\x9a\xa2\xa3\xa4\xa5\xa6\xa7\xa8\xa9\xaa\xb2\xb3\xb4\xb5\xb6\xb7\xb8\xb9\xba\xc2\xc3\xc4\xc5\xc6\xc7\xc8\xc9\xca\xd2\xd3\xd4\xd5\xd6\xd7\xd8\xd9\xda\xe2\xe3\xe4\xe5\xe6\xe7\xe8\xe9\xea\xf2\xf3\xf4\xf5\xf6\xf7\xf8\xf9\xfa\xff\xda\x00\x0c\x03\x01\x00\x02\x11\x03\x11\x00?\x00\xfd\xfc\xa2\x8a(\xa0\x0f\xff\xd9'
        return [fake_jpg for _ in files]
        
    # Mirrors GCSBlobStorageAdapter: uploads return the object path, not a URL.
    def upload_blob(self, session_id: str, filename: str, data: bytes, content_type: str) -> str:
        return f"{session_id}/{filename}"

    def upload_blob_direct(self, blob_path: str, data: bytes, content_type: str) -> str:
        return blob_path

    def generate_signed_url(self, blob_path: str, expiration_minutes: int = 15) -> str:
        return f"http://fake-storage/{blob_path}?signed=true"

    def delete_blob(self, blob_path: str) -> None:
        pass

class FakeTaskQueue(ITaskQueue):
    def enqueue_job(self, job_id: str, session_id: str, room_name: str, photos: List[str], agency_id: str = "default"):
        # In a real system, this would push to Cloud Tasks. For local development/testing,
        # we can simulate the Cloud Task hitting our own webhook synchronously (or async task)
        import asyncio
        async def simulate_webhook():
            from backend.main import _run_process_job_task, CloudTaskPayload
            from backend.main import get_database, get_blob_storage, get_event_publisher
            payload = CloudTaskPayload(job_id=job_id, session_id=session_id, room_name=room_name, photos=photos, agency_id=agency_id)

            await _run_process_job_task(
                payload=payload,
                event_publisher=get_event_publisher(),
                task_queue=self,
                storage=get_blob_storage(),
                db=get_database(),
            )
        # Note: in a pure sync test environment this might fail if event loop isn't running,
        # but FastApi should have an event loop.
        try:
            loop = asyncio.get_running_loop()
            loop.create_task(simulate_webhook())
        except RuntimeError:
            asyncio.run(simulate_webhook())

class FakeEventPublisher(IEventPublisher):
    async def publish_progress(self, session_id: str, room: str, status: str, progress: int = None):
        pass

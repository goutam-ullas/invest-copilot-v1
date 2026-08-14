import zlib
from app.fund_policy.strategic_metadata_acquisition_runtime_v9 import stream_and_process_v9
def stream_and_process_v10(**kwargs):
 try:return stream_and_process_v9(**kwargs)
 except zlib.error as exc:raise ValueError("gzip decoding failed") from exc

import gzip
import pytest
from app.fund_policy.strategic_metadata_acquisition_runtime_v10 import stream_and_process_v10
from app.fund_policy.strategic_metadata_acquisition_runtime_v9 import _pdf_nodes
from app.fund_policy.strategic_metadata_acquisition_runtime_v4 import TARGETS
def _pdf(lines):
 content="BT /F1 12 Tf 14 TL 72 720 Td "+" ".join(f"({line}) Tj T*" for line in lines)+" ET";objects=[b"<< /Type /Catalog /Pages 2 0 R >>",b"<< /Type /Pages /Kids [3 0 R] /Count 1 >>",b"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 612 792] /Resources << /Font << /F1 5 0 R >> >> /Contents 4 0 R >>",f"<< /Length {len(content.encode())} >>\nstream\n{content}\nendstream".encode(),b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>"]
 data=bytearray(b"%PDF-1.4\n");offsets=[0]
 for i,obj in enumerate(objects,1):offsets.append(len(data));data.extend(f"{i} 0 obj\n".encode()+obj+b"\nendobj\n")
 xref=len(data);data.extend(f"xref\n0 {len(objects)+1}\n0000000000 65535 f \n".encode())
 for offset in offsets[1:]:data.extend(f"{offset:010d} 00000 n \n".encode())
 data.extend(f"trailer\n<< /Size {len(objects)+1} /Root 1 0 R >>\nstartxref\n{xref}\n%%EOF\n".encode());return bytes(data)
def test_malformed_gzip_is_classified_ValueError():
 t=TARGETS["global_equity"]
 with pytest.raises(ValueError,match="gzip decoding failed"):stream_and_process_v10(target_id="global_equity",requested_URL=t["URL"],final_URL=t["URL"],status=200,content_type="text/html",content_encoding="gzip",chunks=[b"not gzip"])
def test_real_pdf_parser_locator_and_repeated_numeric_exclusion():
 t=TARGETS["cash_EUR_overnight"];body=_pdf([t["ISIN"],t["benchmark"],t["provider"],"1 2 3 4"]);nodes=_pdf_nodes(body)
 assert any(value==t["provider"] for _,value in nodes) and all(value!="1 2 3 4" for _,value in nodes)
 result=stream_and_process_v10(target_id="cash_EUR_overnight",requested_URL=t["URL"],final_URL=t["URL"],status=200,content_type="application/pdf",content_encoding="identity",chunks=[body])
 assert result["status"]=="success" and result["fields"][0]["source_locator"]["document_kind"]=="PDF_page"

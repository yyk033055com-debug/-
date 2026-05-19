"""Extract plain text from requirement documents."""

from __future__ import annotations


class DocumentParser:
    SUPPORTED = frozenset({"md", "docx", "pdf", "xlsx"})
    MAX_BYTES = 10 * 1024 * 1024

    def extract_text(self, file_path: str, file_type: str) -> str:
        ft = (file_type or "").lower().lstrip(".")
        if ft not in self.SUPPORTED:
            raise ValueError(f"Unsupported file type: {file_type}")
        if ft == "md":
            return self._parse_markdown(file_path)
        if ft == "docx":
            return self._parse_docx(file_path)
        if ft == "pdf":
            return self._parse_pdf(file_path)
        return self._parse_excel(file_path)

    def _parse_markdown(self, path: str) -> str:
        with open(path, "r", encoding="utf-8") as f:
            return f.read()

    def _parse_docx(self, path: str) -> str:
        from docx import Document

        doc = Document(path)
        texts = [p.text for p in doc.paragraphs if p.text.strip()]
        for table in doc.tables:
            for row in table.rows:
                texts.append(" | ".join(cell.text.strip() for cell in row.cells))
        return "\n".join(texts)

    def _parse_pdf(self, path: str) -> str:
        from pypdf import PdfReader

        reader = PdfReader(path)
        parts = []
        for page in reader.pages:
            text = page.extract_text()
            if text:
                parts.append(text)
        return "\n".join(parts)

    def _parse_excel(self, path: str) -> str:
        import openpyxl

        wb = openpyxl.load_workbook(path, read_only=True, data_only=True)
        lines = []
        for sheet_name in wb.sheetnames:
            ws = wb[sheet_name]
            lines.append(f"## Sheet: {sheet_name}")
            for row in ws.iter_rows(values_only=True):
                lines.append("\t".join(str(c) if c is not None else "" for c in row))
        wb.close()
        return "\n".join(lines)

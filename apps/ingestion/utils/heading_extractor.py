import re

class HeadingExtractor:
    @staticmethod
    def extract_headings_markdown(text: str) -> list[dict]:
        headings = []
        # find ## or ###
        for match in re.finditer(r'^(#{2,3})\s+(.+)$', text, flags=re.MULTILINE):
            headings.append({
                'text': match.group(2).strip(),
                'char_pos': match.start()
            })
        return headings

    @staticmethod
    def extract_headings_pdf(text: str) -> list[dict]:
        headings = []
        lines = text.split('\n')
        current_char = 0
        for i, line in enumerate(lines):
            line_len = len(line)
            s_line = line.strip()
            if s_line:
                # Heuristic 1: Short line, ALL CAPS
                if len(s_line) < 80 and s_line.isupper() and any(c.isalpha() for c in s_line):
                    headings.append({'text': s_line, 'char_pos': current_char})
                # Heuristic 2: Short line matching numbered pattern (e.g. 1. Introduction, 1.1 Scope)
                elif len(s_line) < 80 and re.match(r'^(\d+\.)+\s+[A-Z]', s_line):
                    headings.append({'text': s_line, 'char_pos': current_char})
                # Heuristic 3: Short line followed by long line
                elif len(s_line) < 80 and (i + 1) < len(lines) and len(lines[i+1].strip()) > 80:
                    headings.append({'text': s_line, 'char_pos': current_char})
                    
            current_char += line_len + 1 # +1 for \n
        return headings

    @staticmethod
    def get_nearest_heading(headings: list[dict], char_start: int) -> str | None:
        nearest = None
        for h in headings:
            if h['char_pos'] <= char_start:
                nearest = h['text']
            else:
                break
        return nearest[:300] if nearest else None

"""
Semantic code extraction for repository indexing.

Code is converted into natural-language unit descriptions because the
embedding model performs better on intent-rich English than on raw syntax.
"""

from __future__ import annotations

import ast
import logging
import re
from pathlib import Path

logger = logging.getLogger(__name__)


class CodeExtractor:
    SUPPORTED_EXTENSIONS = {
        '.py': 'python',
        '.js': 'javascript',
        '.jsx': 'javascript',
        '.ts': 'javascript',
        '.tsx': 'javascript',
        '.java': 'java',
        '.go': 'go',
        '.md': 'documentation',
        '.rst': 'documentation',
        '.txt': 'documentation',
    }

    JS_FUNCTION_PATTERN = re.compile(
        r'(?:export\s+)?(?:async\s+)?function\s+(\w+)\s*\(',
        re.MULTILINE,
    )
    JS_ARROW_PATTERN = re.compile(
        r'(?:export\s+)?const\s+(\w+)\s*=\s*(?:async\s+)?\(',
        re.MULTILINE,
    )
    JS_CLASS_PATTERN = re.compile(
        r'(?:export\s+)?class\s+(\w+)(?:\s+extends\s+(\w+))?',
        re.MULTILINE,
    )
    JS_JSDOC_PATTERN = re.compile(r'/\*\*([\s\S]*?)\*/', re.MULTILINE)
    JAVA_CLASS_PATTERN = re.compile(r'class\s+(\w+)(?:\s+extends\s+(\w+))?', re.MULTILINE)
    JAVA_METHOD_PATTERN = re.compile(
        r'(?:public|private|protected)?\s*(?:static\s+)?[\w<>\[\]]+\s+(\w+)\s*\(([^)]*)\)\s*\{',
        re.MULTILINE,
    )
    GO_FUNC_PATTERN = re.compile(r'func\s+(?:\(\w+\s+\*?\w+\)\s+)?(\w+)\s*\(([^)]*)\)', re.MULTILINE)

    def extract_python(self, content: str, file_path: str, github_url: str) -> list[dict]:
        if not content.strip():
            return []

        lines = content.splitlines()
        try:
            tree = ast.parse(content)
        except SyntaxError as exc:
            logger.warning("Python parse failed for %s: %s", file_path, exc)
            return []

        imports_map = self._build_python_import_map(tree)
        units: list[dict] = []

        for node in ast.iter_child_nodes(tree):
            if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
                units.append(
                    self._build_python_function_unit(node, lines, file_path, github_url, imports_map)
                )
            elif isinstance(node, ast.ClassDef):
                units.append(
                    self._build_python_class_unit(node, lines, file_path, github_url, imports_map)
                )

        return [unit for unit in units if unit]

    def extract_javascript(self, content: str, file_path: str, github_url: str) -> list[dict]:
        if not content.strip():
            return []

        lines = content.splitlines()
        units: list[dict] = []

        for pattern, code_type in (
            (self.JS_FUNCTION_PATTERN, 'function'),
            (self.JS_ARROW_PATTERN, 'function'),
            (self.JS_CLASS_PATTERN, 'class'),
        ):
            for match in pattern.finditer(content):
                name = match.group(1)
                base_class = match.group(2) if code_type == 'class' else ''
                line_start = content[:match.start()].count('\n') + 1
                line_end = self._guess_block_end(lines, line_start)
                code = self._extract_lines(lines, line_start, line_end)
                jsdoc = self._find_nearest_jsdoc(content, match.start())
                preview = self._preview(code)
                line_url = self._line_github_url(github_url, line_start, line_end)
                representation = (
                    f"JavaScript {code_type} {name} in {file_path} (lines {line_start}-{line_end}). "
                    f"Purpose: {jsdoc or 'No description provided'}. "
                )
                if code_type == 'class' and base_class:
                    representation += f"Inherits from: {base_class}. "
                representation += f"Code preview: {preview} GitHub: {line_url}"
                units.append(
                    {
                        'type': code_type,
                        'name': name,
                        'language': 'javascript',
                        'file_path': file_path,
                        'line_start': line_start,
                        'line_end': line_end,
                        'docstring': jsdoc,
                        'code': code,
                        'text_representation': representation,
                        'github_url': line_url,
                        'metadata': {
                            'base_classes': [base_class] if base_class else [],
                            'decorators': [],
                            'arguments': [],
                            'called_functions': [],
                            'imported_names': [],
                        },
                    }
                )

        return units

    def extract_by_language(
        self,
        content: str,
        file_path: str,
        github_url: str,
        language: str,
    ) -> list[dict]:
        ext = Path(file_path).suffix.lower()
        normalized = (language or self.SUPPORTED_EXTENSIONS.get(ext) or '').lower()
        if normalized == 'python':
            return self.extract_python(content, file_path, github_url)
        if normalized == 'javascript':
            return self.extract_javascript(content, file_path, github_url)
        if normalized == 'java':
            return self._extract_java(content, file_path, github_url)
        if normalized == 'go':
            return self._extract_go(content, file_path, github_url)
        if normalized == 'documentation':
            return [self._build_documentation_unit(content, file_path, github_url)]

        logger.warning("Unsupported code extraction language for %s: %s", file_path, language)
        return []

    def build_chunk_dict(self, unit: dict, repo_name: str, org_name: str) -> dict:
        chunk_text = unit['text_representation']
        metadata = {
            'source_type': 'github',
            'repo_name': repo_name,
            'org_name': org_name,
            'file_path': unit['file_path'],
            'file_name': Path(unit['file_path']).name,
            'file_extension': Path(unit['file_path']).suffix.lower(),
            'file_type': 'code',
            'language': unit.get('language', ''),
            'code_type': unit.get('type', 'module'),
            'function_name': unit.get('name', ''),
            'start_line': unit.get('line_start'),
            'end_line': unit.get('line_end'),
            'line_start': unit.get('line_start'),
            'line_end': unit.get('line_end'),
            'github_url': unit.get('github_url', ''),
            'docstring': unit.get('docstring', ''),
            'called_functions': unit.get('metadata', {}).get('called_functions', []),
            'imported_names': unit.get('metadata', {}).get('imported_names', []),
            'base_classes': unit.get('metadata', {}).get('base_classes', []),
            'decorators': unit.get('metadata', {}).get('decorators', []),
            'arguments': unit.get('metadata', {}).get('arguments', []),
            'code_preview': self._preview(unit.get('code', ''), limit=500),
        }
        return {
            'chunk_text': chunk_text,
            'chunk_index': unit.get('chunk_index', 0),
            'token_count': max(1, len(chunk_text.split())),
            'metadata': metadata,
        }

    def _build_python_function_unit(self, node, lines, file_path, github_url, imports_map):
        line_start = getattr(node, 'lineno', 1)
        line_end = getattr(node, 'end_lineno', line_start)
        code = self._extract_lines(lines, line_start, line_end)
        docstring = ast.get_docstring(node) or ''
        decorators = [self._safe_unparse(d) for d in getattr(node, 'decorator_list', [])]
        arguments = self._extract_python_arguments(node)
        called_functions = sorted(self._collect_called_functions(node))
        imported_names = sorted(self._collect_import_usage(node, imports_map))
        line_url = self._line_github_url(github_url, line_start, line_end)
        text_representation = (
            f"Python function {node.name} in {file_path} (lines {line_start}-{line_end}). "
            f"Purpose: {docstring or 'No description provided'}. "
            f"Arguments: {', '.join(arguments) or 'None'}. "
            f"Decorators: {', '.join(decorators) or 'None'}. "
            f"Calls: {', '.join(called_functions) or 'None'}. "
            f"Imports used: {', '.join(imported_names) or 'None'}. "
            f"Code preview: {self._preview(code)} GitHub: {line_url}"
        )
        return {
            'type': 'function',
            'name': node.name,
            'language': 'python',
            'file_path': file_path,
            'line_start': line_start,
            'line_end': line_end,
            'docstring': docstring,
            'code': code,
            'text_representation': text_representation,
            'github_url': line_url,
            'metadata': {
                'decorators': decorators,
                'arguments': arguments,
                'called_functions': called_functions,
                'imported_names': imported_names,
                'base_classes': [],
            },
        }

    def _build_python_class_unit(self, node, lines, file_path, github_url, imports_map):
        line_start = getattr(node, 'lineno', 1)
        line_end = getattr(node, 'end_lineno', line_start)
        code = self._extract_lines(lines, line_start, line_end)
        docstring = ast.get_docstring(node) or ''
        methods = [
            child.name for child in node.body
            if isinstance(child, (ast.FunctionDef, ast.AsyncFunctionDef))
        ]
        base_classes = [self._safe_unparse(base) for base in getattr(node, 'bases', [])]
        called_functions = sorted(self._collect_called_functions(node))
        imported_names = sorted(self._collect_import_usage(node, imports_map))
        line_url = self._line_github_url(github_url, line_start, line_end)
        text_representation = (
            f"Python class {node.name} in {file_path} (lines {line_start}-{line_end}). "
            f"Inherits from: {', '.join(base_classes) or 'None'}. "
            f"Purpose: {docstring or 'No description provided'}. "
            f"Methods: {', '.join(methods) or 'None'}. "
            f"Calls: {', '.join(called_functions) or 'None'}. "
            f"Imports used: {', '.join(imported_names) or 'None'}. "
            f"Code preview: {self._preview(code)} GitHub: {line_url}"
        )
        return {
            'type': 'class',
            'name': node.name,
            'language': 'python',
            'file_path': file_path,
            'line_start': line_start,
            'line_end': line_end,
            'docstring': docstring,
            'code': code,
            'text_representation': text_representation,
            'github_url': line_url,
            'metadata': {
                'decorators': [],
                'arguments': [],
                'called_functions': called_functions,
                'imported_names': imported_names,
                'base_classes': base_classes,
                'methods': methods,
            },
        }

    def _extract_java(self, content: str, file_path: str, github_url: str) -> list[dict]:
        lines = content.splitlines()
        units = []
        for match in self.JAVA_CLASS_PATTERN.finditer(content):
            name = match.group(1)
            parent = match.group(2) or ''
            line_start = content[:match.start()].count('\n') + 1
            line_end = self._guess_block_end(lines, line_start)
            code = self._extract_lines(lines, line_start, line_end)
            line_url = self._line_github_url(github_url, line_start, line_end)
            units.append({
                'type': 'class',
                'name': name,
                'language': 'java',
                'file_path': file_path,
                'line_start': line_start,
                'line_end': line_end,
                'docstring': '',
                'code': code,
                'text_representation': (
                    f"Java class {name} in {file_path} (lines {line_start}-{line_end}). "
                    f"Inherits from: {parent or 'None'}. Code preview: {self._preview(code)} GitHub: {line_url}"
                ),
                'github_url': line_url,
                'metadata': {'base_classes': [parent] if parent else [], 'called_functions': [], 'imported_names': []},
            })
        for index, match in enumerate(self.JAVA_METHOD_PATTERN.finditer(content), start=len(units)):
            name = match.group(1)
            args = [arg.strip() for arg in match.group(2).split(',') if arg.strip()]
            line_start = content[:match.start()].count('\n') + 1
            line_end = self._guess_block_end(lines, line_start)
            code = self._extract_lines(lines, line_start, line_end)
            line_url = self._line_github_url(github_url, line_start, line_end)
            units.append({
                'type': 'function',
                'name': name,
                'language': 'java',
                'file_path': file_path,
                'line_start': line_start,
                'line_end': line_end,
                'docstring': '',
                'code': code,
                'chunk_index': index,
                'text_representation': (
                    f"Java method {name} in {file_path} (lines {line_start}-{line_end}). "
                    f"Arguments: {', '.join(args) or 'None'}. Code preview: {self._preview(code)} GitHub: {line_url}"
                ),
                'github_url': line_url,
                'metadata': {'arguments': args, 'called_functions': [], 'imported_names': [], 'base_classes': []},
            })
        return units

    def _extract_go(self, content: str, file_path: str, github_url: str) -> list[dict]:
        lines = content.splitlines()
        units = []
        for index, match in enumerate(self.GO_FUNC_PATTERN.finditer(content)):
            name = match.group(1)
            args = [arg.strip() for arg in match.group(2).split(',') if arg.strip()]
            line_start = content[:match.start()].count('\n') + 1
            line_end = self._guess_block_end(lines, line_start)
            code = self._extract_lines(lines, line_start, line_end)
            line_url = self._line_github_url(github_url, line_start, line_end)
            units.append({
                'type': 'function',
                'name': name,
                'language': 'go',
                'file_path': file_path,
                'line_start': line_start,
                'line_end': line_end,
                'docstring': '',
                'code': code,
                'chunk_index': index,
                'text_representation': (
                    f"Go function {name} in {file_path} (lines {line_start}-{line_end}). "
                    f"Arguments: {', '.join(args) or 'None'}. Code preview: {self._preview(code)} GitHub: {line_url}"
                ),
                'github_url': line_url,
                'metadata': {'arguments': args, 'called_functions': [], 'imported_names': [], 'base_classes': []},
            })
        return units

    def _build_documentation_unit(self, content: str, file_path: str, github_url: str) -> dict:
        line_count = max(1, len(content.splitlines()))
        return {
            'type': 'module',
            'name': Path(file_path).name,
            'language': 'documentation',
            'file_path': file_path,
            'line_start': 1,
            'line_end': line_count,
            'docstring': '',
            'code': content,
            'text_representation': (
                f"Documentation file {file_path} (lines 1-{line_count}). "
                f"Summary: {self._preview(content, limit=500)} GitHub: {self._line_github_url(github_url, 1, line_count)}"
            ),
            'github_url': self._line_github_url(github_url, 1, line_count),
            'metadata': {'arguments': [], 'called_functions': [], 'imported_names': [], 'base_classes': []},
        }

    @staticmethod
    def _build_python_import_map(tree: ast.AST) -> dict[str, str]:
        imports_map: dict[str, str] = {}
        for node in ast.iter_child_nodes(tree):
            if isinstance(node, ast.Import):
                for alias in node.names:
                    imports_map[alias.asname or alias.name.split('.')[0]] = alias.name
            elif isinstance(node, ast.ImportFrom):
                module = node.module or ''
                for alias in node.names:
                    imports_map[alias.asname or alias.name] = f"{module}.{alias.name}".strip('.')
        return imports_map

    @staticmethod
    def _extract_python_arguments(node) -> list[str]:
        args = []
        for arg in getattr(node.args, 'args', []):
            label = arg.arg
            if arg.annotation is not None:
                label = f"{label} ({ast.unparse(arg.annotation)})"
            args.append(label)
        return args

    @staticmethod
    def _collect_called_functions(node: ast.AST) -> set[str]:
        calls = set()
        for child in ast.walk(node):
            if isinstance(child, ast.Call):
                if isinstance(child.func, ast.Name):
                    calls.add(child.func.id)
                elif isinstance(child.func, ast.Attribute):
                    calls.add(CodeExtractor._attribute_to_name(child.func))
        return calls

    @staticmethod
    def _collect_import_usage(node: ast.AST, imports_map: dict[str, str]) -> set[str]:
        used = set()
        for child in ast.walk(node):
            if isinstance(child, ast.Name) and child.id in imports_map:
                used.add(imports_map[child.id])
        return used

    @staticmethod
    def _attribute_to_name(attribute: ast.Attribute) -> str:
        parts = []
        current = attribute
        while isinstance(current, ast.Attribute):
            parts.append(current.attr)
            current = current.value
        if isinstance(current, ast.Name):
            parts.append(current.id)
        return '.'.join(reversed(parts))

    @staticmethod
    def _safe_unparse(node: ast.AST) -> str:
        try:
            return ast.unparse(node)
        except Exception:
            return getattr(node, 'id', getattr(node, 'attr', 'unknown'))

    @staticmethod
    def _extract_lines(lines: list[str], line_start: int, line_end: int) -> str:
        return '\n'.join(lines[line_start - 1:line_end]).strip()

    @staticmethod
    def _preview(text: str, limit: int = 300) -> str:
        cleaned = ' '.join((text or '').split())
        if len(cleaned) <= limit:
            return cleaned
        return cleaned[:limit].rstrip() + '...'

    @staticmethod
    def _line_github_url(github_url: str, line_start: int, line_end: int) -> str:
        base = github_url.split('#L', 1)[0]
        return f"{base}#L{line_start}-L{line_end}"

    def _guess_block_end(self, lines: list[str], line_start: int) -> int:
        balance = 0
        started = False
        for index in range(line_start - 1, len(lines)):
            line = lines[index]
            balance += line.count('{')
            if line.count('{') > 0:
                started = True
            balance -= line.count('}')
            if started and balance <= 0:
                return index + 1
        return min(len(lines), line_start + 15)

    def _find_nearest_jsdoc(self, content: str, match_start: int) -> str:
        nearest = ''
        for doc_match in self.JS_JSDOC_PATTERN.finditer(content):
            if doc_match.end() <= match_start:
                nearest = doc_match.group(1)
            else:
                break
        if not nearest:
            return ''
        cleaned = re.sub(r'^\s*\*\s?', '', nearest, flags=re.MULTILINE)
        cleaned = re.sub(r'@[\w-]+.*', '', cleaned)
        return ' '.join(cleaned.split()).strip()

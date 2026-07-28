"""
Graph Marker Parser for LLM Streaming Output

Parses [!graph: {...}] markers from LLM streaming output and extracts graph data.
Supports cross-chunk parsing where markers may be split across multiple chunks.

Marker Format:
    [!graph: {"pid": 3, "title": "主力资金表现", "type": "bar_graph", "parameters": {}}]

Usage:
    buffer = GraphBuffer()
    cleaned_text, graphs = buffer.append(chunk)
    # cleaned_text: text with markers removed
    # graphs: list of GraphInfo objects
"""
from dataclasses import dataclass, field
from typing import Dict, List, Optional, Tuple, Set
import json
import re


@dataclass
class GraphInfo:
    """Graph data extracted from [!graph: {...}] marker"""
    pid: int
    title: str
    type: str = ""
    parameters: Optional[Dict] = field(default_factory=dict)
    
    def __post_init__(self):
        if self.parameters is None:
            self.parameters = {}


class GraphBuffer:
    """
    Buffer for parsing [!graph: {...}] markers from streaming LLM output.
    
    Features:
    - Detects and extracts graph markers
    - Handles cross-chunk parsing (markers split across chunks)
    - Removes markers from text output
    - Deduplicates graphs by pid
    
    Example:
        buffer = GraphBuffer()
        
        # Single chunk with complete marker
        text = "Analysis:\\n[!graph: {\\"pid\\": 1, \\"title\\": \\"Chart\\"}]\\nConclusion"
        cleaned, graphs = buffer.append(text)
        # cleaned = "Analysis:\\n\\nConclusion"
        # graphs = [GraphInfo(pid=1, title="Chart")]
        
        # Cross-chunk parsing
        buffer = GraphBuffer()
        cleaned1, graphs1 = buffer.append("Text [!graph: {\\"pi")
        cleaned2, graphs2 = buffer.append("d\\": 1}] end")
        final_text, final_graphs = buffer.flush()
    """
    
    # Marker pattern: [!graph: {...}]
    MARKER_START = "[!graph:"
    MARKER_PREFIX_CHARS = "[!"  # First two chars of marker
    MARKER_END = "]"
    
    def __init__(self):
        self._buffer: str = ""  # Buffer for incomplete markers
        self._sent_pids: Set[int] = set()  # Track sent graph pids for deduplication
    
    def append(self, chunk: str) -> Tuple[str, List[GraphInfo]]:
        """
        Append a chunk and extract any complete graph markers.
        
        Args:
            chunk: Text chunk from LLM streaming output
            
        Returns:
            Tuple of (cleaned_text, list_of_graphs)
            - cleaned_text: Text with graph markers removed
            - list_of_graphs: List of GraphInfo objects extracted from markers
        """
        if not chunk:
            return "", []
        
        # Combine with any existing buffer
        text = self._buffer + chunk
        self._buffer = ""
        
        cleaned_parts: List[str] = []
        graphs: List[GraphInfo] = []
        pos = 0
        
        while pos < len(text):
            # Look for '[' which could start a marker
            bracket_idx = text.find('[', pos)
            
            if bracket_idx == -1:
                # No more potential markers, append remaining text
                cleaned_parts.append(text[pos:])
                break
            
            # Append text before the bracket
            cleaned_parts.append(text[pos:bracket_idx])
            
            # Check what follows the bracket
            remaining = text[bracket_idx:]
            
            if remaining.startswith(self.MARKER_START):
                # Complete marker start "[!graph:"
                # Find the JSON content and closing bracket
                json_start = bracket_idx + len(self.MARKER_START)
                json_content, json_end = self._extract_json(text, json_start)
                
                if json_content is None:
                    # Incomplete marker - buffer it for next chunk
                    self._buffer = remaining
                    break
                
                # Parse the JSON
                graph_info = self._parse_graph_json(json_content)
                if graph_info:
                    # Check for duplicate
                    if graph_info.pid not in self._sent_pids:
                        self._sent_pids.add(graph_info.pid)
                        graphs.append(graph_info)
                
                # Move past the marker
                pos = json_end + 1
            
            elif self._could_be_marker_start(remaining):
                # Could be start of "[!graph:" but not complete yet
                # Buffer it for next chunk
                self._buffer = remaining
                break
            
            else:
                # Not a marker - but '[' could be start of "[!graph:"
                # We need to buffer the '[' if it might be followed by "!graph:"
                # Check if there's more text after '['
                if len(remaining) == 1:
                    # Just '[' at end - buffer it for next chunk
                    self._buffer = remaining
                    break
                elif remaining[1] == '!':
                    # Could be "[!...", check if it's potentially "[!graph:"
                    if self._could_be_marker_start(remaining):
                        self._buffer = remaining
                        break
                    # It's "[!" but not "[!graph:", output as normal text
                    cleaned_parts.append('[')
                    pos = bracket_idx + 1
                else:
                    # '[' followed by non-'!', output as normal text
                    cleaned_parts.append('[')
                    pos = bracket_idx + 1
        
        cleaned_text = "".join(cleaned_parts)
        return cleaned_text, graphs
    
    def _could_be_marker_start(self, text: str) -> bool:
        """Check if text could be a prefix of [!graph:"""
        if not text:
            return False
        # text starts with '[', check if it could become "[!graph:"
        # Cases: "[", "[!", "[!g", "[!gr", ..., "[!graph" (incomplete)
        return self.MARKER_START.startswith(text) and len(text) < len(self.MARKER_START)
    
    def flush(self) -> Tuple[str, List[GraphInfo]]:
        """
        Flush any remaining buffer content.
        
        Call this at the end of streaming to get any remaining text.
        Note: Incomplete markers will be returned as-is (not parsed).
        
        Returns:
            Tuple of (remaining_text, empty_list)
        """
        remaining = self._buffer
        self._buffer = ""
        # Don't try to parse incomplete markers - just return the text
        return remaining, []
    
    def reset(self):
        """Reset the buffer state and deduplication tracking."""
        self._buffer = ""
        self._sent_pids.clear()
    
    def _extract_json(self, text: str, start_pos: int) -> Tuple[Optional[str], int]:
        """
        Extract JSON object from text starting at start_pos.
        
        Uses brace counting to handle nested JSON objects.
        
        Args:
            text: Full text
            start_pos: Position where JSON should start
            
        Returns:
            Tuple of (json_string, end_position) or (None, -1) if incomplete
        """
        if start_pos >= len(text):
            return None, -1
        
        # Skip whitespace
        pos = start_pos
        while pos < len(text) and text[pos] in ' \t\n\r':
            pos += 1
        
        if pos >= len(text):
            return None, -1
        
        # Expect opening brace
        if text[pos] != '{':
            return None, -1
        
        # Count braces to find the matching closing brace
        brace_count = 0
        json_start = pos
        
        while pos < len(text):
            char = text[pos]
            
            if char == '{':
                brace_count += 1
            elif char == '}':
                brace_count -= 1
                if brace_count == 0:
                    # Found matching closing brace
                    json_content = text[json_start:pos + 1]
                    
                    # Check if followed by closing bracket
                    next_pos = pos + 1
                    while next_pos < len(text) and text[next_pos] in ' \t\n\r':
                        next_pos += 1
                    
                    if next_pos < len(text) and text[next_pos] == self.MARKER_END:
                        return json_content, next_pos
                    else:
                        # No closing bracket yet - incomplete
                        return None, -1
            
            pos += 1
        
        # Incomplete JSON
        return None, -1
    
    def _parse_graph_json(self, json_str: str) -> Optional[GraphInfo]:
        """
        Parse JSON string into GraphInfo object.
        
        Args:
            json_str: JSON string like '{"pid": 3, "title": "...", "type": "..."}'
            
        Returns:
            GraphInfo object or None if parsing fails
        """
        try:
            data = json.loads(json_str)
            
            pid = data.get("pid")
            title = data.get("title", "")
            graph_type = data.get("type", "")
            parameters = data.get("parameters", {})
            
            if pid is None:
                return None
            
            return GraphInfo(
                pid=int(pid),
                title=str(title),
                type=str(graph_type),
                parameters=parameters if isinstance(parameters, dict) else {}
            )
        except (json.JSONDecodeError, ValueError, TypeError) as e:
            # Log error if needed
            return None

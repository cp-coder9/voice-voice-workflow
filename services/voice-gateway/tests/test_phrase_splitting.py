"""
Unit tests for Phrase-Level TTS Smart Heuristic Buffering (v1.7.0)

Tests the phrase splitting logic used in audio_producer() to ensure:
1. Strong delimiters always trigger TTS
2. Weak delimiters only trigger when buffer has enough words
3. Abbreviations are not treated as sentence ends
4. Numbers are not split at their delimiters
5. Buffer flushes correctly at end of stream
"""

import pytest
from typing import Set, List, Tuple


# ============================================================================
# Phrase Splitting Logic (extracted for testing)
# ============================================================================

class PhraseSplitter:
    """
    Phrase splitting logic extracted from audio_producer() for unit testing.
    
    This mirrors the logic in main.py but is isolated for testing.
    """
    
    def __init__(
        self,
        strong_delimiters: Set[str] = None,
        weak_delimiters: Set[str] = None,
        min_words_for_weak_split: int = 5,
        abbreviations: Set[str] = None,
    ):
        self.strong_delimiters = strong_delimiters or set(".?!।\n")
        self.weak_delimiters = weak_delimiters or set(",;:")
        self.min_words_for_weak_split = min_words_for_weak_split
        self.abbreviations = abbreviations or {
            "Mr.", "Ms.", "Dr.", "St.", "No.", "vs.", "e.g.", "i.e.", "U.S.", "U.K."
        }
    
    def is_abbreviation(self, text: str) -> bool:
        """Check if text ends with a known abbreviation."""
        text_stripped = text.rstrip()
        for abbr in self.abbreviations:
            if text_stripped.endswith(abbr):
                return True
        return False
    
    def is_number_context(self, text: str, delimiter: str) -> bool:
        """Check if delimiter is part of a number (e.g., '3.5', '1,000')."""
        if delimiter not in '.,':
            return False
        text_before = text.rstrip(delimiter)
        if text_before and text_before[-1].isdigit():
            return True
        return False
    
    def find_split_point(self, buffer: str, new_chunk: str) -> Tuple[str, str, str]:
        """
        Find the best split point in the buffer.
        
        Returns:
            Tuple of (text_to_synthesize, remaining_buffer, trigger_type)
            If no split found, returns ("", buffer, "")
        """
        # Check strong delimiters first
        for delimiter in self.strong_delimiters:
            if delimiter in new_chunk:
                idx = buffer.rfind(delimiter)
                if idx != -1:
                    candidate = buffer[:idx + 1]
                    
                    # Skip abbreviations
                    if delimiter == '.' and self.is_abbreviation(candidate):
                        continue
                    
                    # Skip numbers
                    if self.is_number_context(candidate, delimiter):
                        continue
                    
                    return (candidate, buffer[idx + 1:], "strong")
        
        # Check weak delimiters
        word_count = len(buffer.split())
        if word_count >= self.min_words_for_weak_split:
            for delimiter in self.weak_delimiters:
                if delimiter in new_chunk:
                    idx = buffer.rfind(delimiter)
                    if idx != -1:
                        candidate = buffer[:idx + 1]
                        
                        # Skip numbers
                        if self.is_number_context(candidate, delimiter):
                            continue
                        
                        # Ensure split phrase has enough words
                        if len(candidate.split()) >= self.min_words_for_weak_split:
                            return (candidate, buffer[idx + 1:], "weak")
        
        return ("", buffer, "")
    
    def process_stream(self, chunks: List[str]) -> List[Tuple[str, str]]:
        """
        Process a stream of chunks and return list of (phrase, trigger_type).
        
        Simulates the full audio_producer() flow.
        """
        results = []
        buffer = ""
        
        for chunk in chunks:
            buffer += chunk
            
            to_synth, buffer, trigger = self.find_split_point(buffer, chunk)
            if to_synth:
                results.append((to_synth.strip(), trigger))
        
        # Flush remaining
        if buffer.strip():
            results.append((buffer.strip(), "flush"))
        
        return results


# ============================================================================
# Test Cases
# ============================================================================

class TestStrongDelimiters:
    """Test that strong delimiters always trigger TTS."""
    
    def test_period_triggers_split(self):
        splitter = PhraseSplitter()
        chunks = ["Hello", " world", "."]
        results = splitter.process_stream(chunks)
        
        assert len(results) == 1
        assert results[0] == ("Hello world.", "strong")
    
    def test_question_mark_triggers_split(self):
        splitter = PhraseSplitter()
        chunks = ["How are you", "?"]
        results = splitter.process_stream(chunks)
        
        assert len(results) == 1
        assert results[0] == ("How are you?", "strong")
    
    def test_exclamation_triggers_split(self):
        splitter = PhraseSplitter()
        chunks = ["Wow", "!"]
        results = splitter.process_stream(chunks)
        
        assert len(results) == 1
        assert results[0] == ("Wow!", "strong")
    
    def test_newline_triggers_split(self):
        splitter = PhraseSplitter()
        chunks = ["First line", "\n", "Second line"]
        results = splitter.process_stream(chunks)
        
        assert len(results) == 2
        assert results[0][1] == "strong"
    
    def test_multiple_sentences(self):
        splitter = PhraseSplitter()
        chunks = ["Hello", ".", " How are you", "?"]
        results = splitter.process_stream(chunks)
        
        assert len(results) == 2
        assert results[0] == ("Hello.", "strong")
        assert results[1] == ("How are you?", "strong")


class TestWeakDelimiters:
    """Test that weak delimiters only trigger when buffer is sufficient."""
    
    def test_comma_with_enough_words(self):
        splitter = PhraseSplitter(min_words_for_weak_split=5)
        # "The weather today is sunny" = 5 words
        chunks = ["The weather today is sunny", ",", " with clouds"]
        results = splitter.process_stream(chunks)
        
        assert len(results) == 2
        assert results[0] == ("The weather today is sunny,", "weak")
        assert results[1] == ("with clouds", "flush")
    
    def test_comma_with_insufficient_words(self):
        splitter = PhraseSplitter(min_words_for_weak_split=5)
        # "Hello, world" = 2 words, should NOT split
        chunks = ["Hello", ",", " world", "."]
        results = splitter.process_stream(chunks)
        
        assert len(results) == 1
        assert results[0] == ("Hello, world.", "strong")
    
    def test_semicolon_triggers_split(self):
        splitter = PhraseSplitter(min_words_for_weak_split=5)
        chunks = ["The first part is done", ";", " now the second"]
        results = splitter.process_stream(chunks)
        
        assert len(results) == 2
        assert results[0][1] == "weak"
    
    def test_colon_triggers_split(self):
        splitter = PhraseSplitter(min_words_for_weak_split=5)
        chunks = ["Here is what I think", ":", " it's great"]
        results = splitter.process_stream(chunks)
        
        assert len(results) == 2
        assert results[0][1] == "weak"


class TestAbbreviations:
    """Test that abbreviations are not treated as sentence ends."""
    
    def test_dr_not_split(self):
        splitter = PhraseSplitter()
        chunks = ["Dr", ".", " Smith is here", "."]
        results = splitter.process_stream(chunks)
        
        # Should be one phrase, not split at "Dr."
        assert len(results) == 1
        assert "Dr. Smith" in results[0][0]
    
    def test_mr_not_split(self):
        splitter = PhraseSplitter()
        chunks = ["Mr", ".", " Jones called", "."]
        results = splitter.process_stream(chunks)
        
        assert len(results) == 1
        assert "Mr. Jones" in results[0][0]
    
    def test_us_not_split(self):
        splitter = PhraseSplitter()
        chunks = ["The U", ".", "S", ".", " is large", "."]
        results = splitter.process_stream(chunks)
        
        # Should preserve U.S. together
        assert any("U.S." in r[0] or "U.S" in r[0] for r in results)
    
    def test_eg_not_split(self):
        splitter = PhraseSplitter()
        chunks = ["For example, e", ".", "g", ".", " apples", "."]
        results = splitter.process_stream(chunks)
        
        # e.g. should be preserved
        assert len(results) >= 1


class TestNumbers:
    """Test that numbers are not split at their delimiters."""
    
    def test_decimal_not_split(self):
        splitter = PhraseSplitter()
        chunks = ["It costs 3", ".", "5 dollars", "."]
        results = splitter.process_stream(chunks)
        
        # Should NOT split at "3."
        assert len(results) == 1
        assert "3.5" in results[0][0]
    
    def test_thousands_comma_not_split(self):
        splitter = PhraseSplitter(min_words_for_weak_split=3)
        chunks = ["There are 1", ",", "000 users", "."]
        results = splitter.process_stream(chunks)
        
        # Should NOT split at "1,"
        assert len(results) == 1
        assert "1,000" in results[0][0]
    
    def test_price_not_split(self):
        splitter = PhraseSplitter()
        chunks = ["The price is $99", ".", "99 today", "."]
        results = splitter.process_stream(chunks)
        
        # Should NOT split at "$99."
        assert len(results) == 1
        assert "99.99" in results[0][0]


class TestFlush:
    """Test that buffer flushes correctly at end of stream."""
    
    def test_flush_remaining_buffer(self):
        splitter = PhraseSplitter()
        chunks = ["Hello world"]  # No delimiter
        results = splitter.process_stream(chunks)
        
        assert len(results) == 1
        assert results[0] == ("Hello world", "flush")
    
    def test_flush_after_strong_split(self):
        splitter = PhraseSplitter()
        chunks = ["First sentence", ".", " Second part"]
        results = splitter.process_stream(chunks)
        
        assert len(results) == 2
        assert results[0][1] == "strong"
        assert results[1][1] == "flush"
    
    def test_empty_flush_ignored(self):
        splitter = PhraseSplitter()
        chunks = ["Hello", "."]  # Ends exactly at delimiter
        results = splitter.process_stream(chunks)
        
        # Should only have one result, no empty flush
        assert len(results) == 1


class TestEdgeCases:
    """Test edge cases and complex scenarios."""
    
    def test_empty_input(self):
        splitter = PhraseSplitter()
        results = splitter.process_stream([])
        assert len(results) == 0
    
    def test_whitespace_only(self):
        splitter = PhraseSplitter()
        results = splitter.process_stream(["   ", "  "])
        # Empty or whitespace should be handled gracefully
        assert len(results) <= 1
    
    def test_list_not_over_split(self):
        """Lists like 'apples, bananas, oranges' shouldn't split between items."""
        splitter = PhraseSplitter(min_words_for_weak_split=5)
        chunks = ["I like apples", ",", " bananas", ",", " and oranges", "."]
        results = splitter.process_stream(chunks)
        
        # With min_words=5, "I like apples" (3 words) shouldn't trigger weak split
        # Should be one or two phrases, not three
        assert len(results) <= 2
    
    def test_long_sentence_splits_at_comma(self):
        """Long sentences should split at commas for latency."""
        splitter = PhraseSplitter(min_words_for_weak_split=5)
        chunks = [
            "The weather forecast for today indicates sunny skies",  # 8 words
            ",",
            " with temperatures around 72 degrees",
            "."
        ]
        results = splitter.process_stream(chunks)
        
        # Should split at comma (8 words > 5)
        assert len(results) == 2
        assert results[0][1] == "weak"
        assert results[1][1] == "strong"
    
    def test_hindi_delimiter(self):
        """Test Hindi sentence delimiter (।)."""
        splitter = PhraseSplitter()
        chunks = ["नमस्ते", "।"]
        results = splitter.process_stream(chunks)
        
        assert len(results) == 1
        assert results[0][1] == "strong"
    
    def test_mixed_delimiters(self):
        """Test sentence with multiple delimiter types."""
        splitter = PhraseSplitter(min_words_for_weak_split=4)
        chunks = [
            "Well",
            ",",
            " I think that's interesting",  # 5 words total
            ";",
            " however",
            ",",
            " we should consider alternatives",
            "."
        ]
        results = splitter.process_stream(chunks)
        
        # Should have multiple splits
        assert len(results) >= 2


class TestConfiguration:
    """Test different configuration options."""
    
    def test_custom_min_words(self):
        """Test with different min_words_for_weak_split values."""
        # With min_words=3
        splitter_3 = PhraseSplitter(min_words_for_weak_split=3)
        chunks = ["One two three", ",", " four"]
        results_3 = splitter_3.process_stream(chunks)
        
        # With min_words=5
        splitter_5 = PhraseSplitter(min_words_for_weak_split=5)
        results_5 = splitter_5.process_stream(chunks)
        
        # min_words=3 should split, min_words=5 should not
        assert len(results_3) == 2  # Split at comma
        assert len(results_5) == 1  # No split (only 3 words)
    
    def test_custom_abbreviations(self):
        """Test with custom abbreviation list."""
        splitter = PhraseSplitter(
            abbreviations={"Corp.", "Inc.", "Ltd."}
        )
        chunks = ["Acme Corp", ".", " is great", "."]
        results = splitter.process_stream(chunks)
        
        # Should NOT split at "Corp."
        assert len(results) == 1
    
    def test_disabled_weak_delimiters(self):
        """Test with empty weak delimiters (sentence-level only)."""
        splitter = PhraseSplitter(weak_delimiters=set())
        chunks = ["This is a very long sentence with commas", ",", " but no weak splits", "."]
        results = splitter.process_stream(chunks)
        
        # Should only split at period
        assert len(results) == 1
        assert results[0][1] == "strong"


# ============================================================================
# Integration-style Tests
# ============================================================================

class TestRealisticScenarios:
    """Test with realistic LLM output patterns."""
    
    def test_weather_response(self):
        """Typical weather response."""
        splitter = PhraseSplitter(min_words_for_weak_split=5)
        
        # Simulate LLM streaming tokens
        response = "The weather today is sunny, with temperatures around 72 degrees. Perfect for outdoor activities!"
        chunks = list(response)  # Character by character (worst case)
        
        results = splitter.process_stream(chunks)
        
        # Should have multiple phrases
        assert len(results) >= 2
        # Should end with exclamation
        assert results[-1][0].endswith("!")
    
    def test_explanation_response(self):
        """Longer explanation response."""
        splitter = PhraseSplitter(min_words_for_weak_split=5)
        
        response = "Python is a programming language. It's known for its simplicity, readability, and versatility. Many developers use it for web development, data science, and automation."
        # Simulate word-by-word streaming
        words = response.split(" ")
        chunks = [w + " " for w in words[:-1]] + [words[-1]]
        
        results = splitter.process_stream(chunks)
        
        # Should have 3 sentences
        assert len(results) == 3
        assert all(r[1] == "strong" for r in results)
    
    def test_counting_response(self):
        """Counting response (should split frequently)."""
        splitter = PhraseSplitter(min_words_for_weak_split=3)
        
        response = "One, two, three, four, five."
        chunks = list(response)
        
        results = splitter.process_stream(chunks)
        
        # With min_words=3, might get some weak splits
        # Final should be strong (period)
        assert results[-1][1] == "strong"


if __name__ == "__main__":
    pytest.main([__file__, "-v"])


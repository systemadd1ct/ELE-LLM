# Copyright (c) 2026 Michael Trejo
# SPDX-License-Identifier: MIT
"""
Memory Entity Extractor for ELE Assistant.
Uses LLM to extract entities, facts, and relationships from conversations.
"""
import json
import logging
from typing import List, Dict, Any, Optional, Tuple, Callable
from datetime import datetime

logger = logging.getLogger(__name__)


class MemoryEntityExtractor:
    """
    Extracts structured memory from conversations using LLM.
    Identifies entities, facts, categories, and relationships.
    """
    
    def __init__(self, generation_func: Callable = None):
        """
        Initialize with a generation function that can handle both local and cloud models.
        The generation function should accept: model_name, prompt, system, temperature, max_tokens
        and return a dict with 'response' key.
        """
        self.generation_func = generation_func
        
    def extract_from_conversation(self, 
                                  user_message: str, 
                                  assistant_response: str = "",
                                  existing_entities: Dict = None,
                                  model_name: str = None) -> Dict[str, Any]:
        """
        Extract entities, facts, and relationships from a conversation turn.
        
        Args:
            user_message: The user's message
            assistant_response: The assistant's response (for context)
            existing_entities: Previously known entities for reference
            model_name: Model to use for this extraction
            
        Returns:
            Dictionary with extracted memory items
        """
        if not self.generation_func or not model_name:
            logger.warning("No generation function or model name available for extraction. Skipping.")
            return {"entities": [], "facts": [], "relationships": [], "temporal_indicators": []}
        
        return self._extract_with_llm(user_message, assistant_response, existing_entities, model_name)
    
    def _extract_with_llm(self, 
                          user_message: str, 
                          assistant_response: str,
                          existing_entities: Dict = None,
                          model_name: str = None) -> Dict[str, Any]:
        """
        Use LLM to extract structured memory.
        """
        # Build prompt for extraction
        prompt = self._build_extraction_prompt(user_message, assistant_response, existing_entities)
        
        try:
            # Call generation function (handles both local and cloud)
            result = self.generation_func(
                model_name=model_name,
                prompt=prompt,
                system="You are a memory extraction system. Extract entities, facts, and relationships from conversations. Return ONLY valid JSON.",
                temperature=0.1,
                max_tokens=1000
            )
            
            response_text = result.get('response', '')
            
            # Parse JSON response
            extracted = self._parse_llm_response(response_text)
            
            # Validate and clean
            return self._validate_extraction(extracted)
            
        except Exception as e:
            logger.error(f"LLM extraction failed: {e}")
            raise
    
    def _build_extraction_prompt(self, 
                                 user_message: str, 
                                 assistant_response: str,
                                 existing_entities: Dict = None) -> str:
        """
        Build prompt for LLM extraction.
        """
        existing_context = ""
        if existing_entities:
            existing_context = f"\nPreviously known about user: {json.dumps(existing_entities, indent=2)}\n"
        
        return f"""Extract all personal information, entities, and relationships from this conversation.

USER MESSAGE: "{user_message}"
ASSISTANT RESPONSE: "{assistant_response}"
{existing_context}

Identify:
1. ENTITIES - People, projects, topics, locations, or anything else mentioned
2. FACTS - Specific information about entities (characteristics, preferences, connections)
3. RELATIONSHIPS - How entities are connected to each other
4. CONFIDENCE - How confident are you this is correct (0.0-1.0)
5. TEMPORAL - Is this current information or historical?

Return JSON in this exact format:
{{
  "entities": [
    {{
      "name": "entity name",
      "type": "string describing what kind of entity"
    }}
  ],
  "facts": [
    {{
      "fact": "the extracted fact",
      "category": "string describing the category of information",
      "confidence": 0.95,
      "is_current": true,
      "entity": "entity this fact relates to",
      "attribute": "string describing what aspect of the entity this fact covers"
    }}
  ],
  "relationships": [
    {{
      "from_entity": "entity name",
      "to_entity": "entity name",
      "relationship_type": "string describing how they are connected",
      "confidence": 0.95,
      "bidirectional": true
    }}
  ],
  "temporal_indicators": [
    {{
      "fact": "fact with time context",
      "timestamp": "when it applies",
      "is_past": false
    }}
  ]
}}

Return ONLY the JSON, no other text.
"""
    
    def _parse_llm_response(self, response_text: str) -> Dict:
        """Parse and clean LLM JSON response."""
        try:
            # Find JSON in response
            start = response_text.find('{')
            end = response_text.rfind('}') + 1
            if start >= 0 and end > start:
                json_str = response_text[start:end]
                return json.loads(json_str)
        except:
            pass
        return {"entities": [], "facts": [], "relationships": [], "temporal_indicators": []}
    
    def _validate_extraction(self, extracted: Dict) -> Dict:
        """Ensure extracted data has required fields."""
        validated = {
            "entities": [],
            "facts": [],
            "relationships": [],
            "temporal_indicators": []
        }
        
        # Validate entities
        for entity in extracted.get("entities", []):
            if isinstance(entity, dict) and "name" in entity:
                validated["entities"].append({
                    "name": entity["name"],
                    "type": entity.get("type", "unknown")
                })
        
        # Validate facts
        for fact in extracted.get("facts", []):
            if isinstance(fact, dict) and "fact" in fact:
                validated["facts"].append({
                    "fact": fact["fact"],
                    "category": fact.get("category", "general"),
                    "confidence": min(1.0, max(0.0, float(fact.get("confidence", 0.7)))),
                    "is_current": fact.get("is_current", True),
                    "entity": fact.get("entity", "user"),
                    "attribute": fact.get("attribute", "general")
                })
        
        # Validate relationships
        for rel in extracted.get("relationships", []):
            if isinstance(rel, dict) and "from_entity" in rel and "to_entity" in rel and "relationship_type" in rel:
                validated["relationships"].append({
                    "from_entity": rel["from_entity"],
                    "to_entity": rel["to_entity"],
                    "relationship_type": rel["relationship_type"],
                    "confidence": min(1.0, max(0.0, float(rel.get("confidence", 0.8)))),
                    "bidirectional": rel.get("bidirectional", False)
                })
        
        return validated
    
    def merge_with_existing(self, 
                           new_extraction: Dict, 
                           existing_facts: List[Dict]) -> Tuple[List[Dict], List[Dict]]:
        """
        Merge new extraction with existing facts.
        Returns (facts_to_add, facts_to_supersede)
        """
        to_add = []
        to_supersede = []
        
        # Group existing facts by entity and attribute
        existing_by_key = {}
        for fact in existing_facts:
            if "entity" in fact and "attribute" in fact:
                key = f"{fact['entity']}:{fact['attribute']}"
                existing_by_key[key] = fact
        
        # Check each new fact
        for new_fact in new_extraction.get("facts", []):
            if "entity" not in new_fact:
                new_fact["entity"] = "user"
            if "attribute" not in new_fact:
                new_fact["attribute"] = "general"
            
            key = f"{new_fact['entity']}:{new_fact['attribute']}"
            
            if key in existing_by_key:
                existing = existing_by_key[key]
                
                # If content changed, supersede old
                if existing.get("fact") != new_fact["fact"]:
                    to_supersede.append(existing.get("id", key))
                    to_add.append(new_fact)
                # If same, ignore
            else:
                to_add.append(new_fact)
        
        return to_add, to_supersede
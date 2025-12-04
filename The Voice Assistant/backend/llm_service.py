import logging
import re
import json
from typing import List, Dict, Tuple, Optional, Any, Set
from sentence_transformers import SentenceTransformer, util
import threading
import time
import numpy as np
from collections import defaultdict, deque

logging.basicConfig(level=logging.INFO)
logger = logging.getLogger(__name__)


# -----------------------------
# Small helper: detect casual/generic chit-chat
# -----------------------------
GENERIC_SHORT_PATTERNS = [
    r"^\s*(hi|hello|hey)\b",
    r"how are you\??",
    r"what's up\??",
    r"who are you\??",
    r"what is your name\??",
]

def is_generic_short(q: str) -> bool:
    if not q:
        return True
    q = q.lower().strip()
    for p in GENERIC_SHORT_PATTERNS:
        if re.search(p, q):
            return True
    return False


# -----------------------------
# Context Manager for conversation tracking
# -----------------------------
class ContextManager:
    """Manages conversation context and history"""
    
    def __init__(self, max_history=5):
        self.max_history = max_history
        self.contexts = {}  # key: client_context -> conversation context
        
    def get_context(self, client_context: str) -> Dict:
        """Get or create context for client"""
        key = client_context or "__default__"
        if key not in self.contexts:
            self.contexts[key] = {
                "history": deque(maxlen=self.max_history),
                "current_topic": None,
                "current_entities": set(),
                "last_intent": None,
                "topic_history": deque(maxlen=3),
                "qna_history": deque(maxlen=self.max_history),
                "context_window": []  # Current active context window
            }
        return self.contexts[key]
    
    def update_context(self, client_context: str, user_question: str, 
                      matched_question: str, answer: str, entities: Dict):
        """Update conversation context with new interaction"""
        context = self.get_context(client_context)
        
        # Add to history
        history_entry = {
            "user_question": user_question,
            "matched_question": matched_question,
            "answer": answer,
            "entities": entities,
            "timestamp": time.time()
        }
        
        context["history"].append(history_entry)
        context["qna_history"].append((matched_question, answer))
        
        # Update current topic based on matched question
        if matched_question:
            new_topic = self._extract_topic_from_question(matched_question)
            if new_topic:
                context["current_topic"] = new_topic
                context["topic_history"].append(new_topic)
        
        # Update entities
        if entities:
            for entity_type, entity_list in entities.items():
                for entity in entity_list:
                    context["current_entities"].add(f"{entity_type}:{entity}")
        
        # Keep only recent entities (last 10)
        if len(context["current_entities"]) > 10:
            context["current_entities"] = set(list(context["current_entities"])[-10:])
        
        # Update context window (questions relevant to current topic)
        self._update_context_window(context, matched_question, answer)
        
        return context
    
    def _extract_topic_from_question(self, question: str) -> str:
        """Extract main topic from question"""
        # Remove question words and common verbs
        stop_words = {'what', 'who', 'where', 'when', 'why', 'how', 'is', 'are', 
                     'does', 'do', 'can', 'could', 'would', 'should', 'tell', 'explain'}
        
        words = question.lower().split()
        filtered_words = [w for w in words if w not in stop_words and len(w) > 2]
        
        if filtered_words:
            # Take last 2-3 words as topic
            return ' '.join(filtered_words[-min(3, len(filtered_words)):])
        return question
    
    def _update_context_window(self, context: Dict, question: str, answer: str):
        """Update the context window with relevant information"""
        # Extract key info from answer for context
        key_info = self._extract_key_info(answer)
        if key_info:
            context["context_window"].append({
                "question": question,
                "key_info": key_info
            })
        
        # Keep only recent context (last 3 interactions)
        if len(context["context_window"]) > 3:
            context["context_window"] = context["context_window"][-3:]
    
    def _extract_key_info(self, text: str) -> List[str]:
        """Extract key information points from text"""
        # Simple extraction: look for facts, definitions, important phrases
        sentences = re.split(r'[.!?]+', text)
        key_info = []
        
        for sentence in sentences:
            sentence = sentence.strip()
            if len(sentence) > 10:  # Meaningful sentence
                # Check for key patterns
                patterns = [
                    r'(\w+) is (?:a|an|the) (\w+(?:\s+\w+)*)',
                    r'(\w+) are (?:a|an|the) (\w+(?:\s+\w+)*)',
                    r'(\w+(?:\s+\w+)*) (?:means|refers to|is defined as)',
                    r'(?:The|the) (\w+(?:\s+\w+)*) (?:is|are)',
                ]
                
                for pattern in patterns:
                    match = re.search(pattern, sentence, re.IGNORECASE)
                    if match:
                        key_info.append(sentence)
                        break
        
        return key_info[:2]  # Return up to 2 key points
    
    def get_relevant_context(self, client_context: str, current_question: str) -> Dict:
        """Get relevant context for current question"""
        context = self.get_context(client_context)
        
        relevant_info = {
            "current_topic": context["current_topic"],
            "recent_entities": list(context["current_entities"])[-5:],
            "topic_history": list(context["topic_history"]),
            "context_window": context["context_window"][-2:],  # Last 2 context items
            "is_follow_up": self._is_contextual_follow_up(current_question, context)
        }
        
        return relevant_info
    
    def _is_contextual_follow_up(self, question: str, context: Dict) -> bool:
        """Check if question is a follow-up based on context"""
        question_lower = question.lower()
        
        # Check for explicit follow-up indicators
        follow_up_indicators = [
            'tell me more', 'explain', 'what about', 'how about',
            'what else', 'and', 'also', 'too', 'as well',
            'in addition', 'furthermore', 'moreover'
        ]
        
        for indicator in follow_up_indicators:
            if indicator in question_lower:
                return True
        
        # Check for pronouns that refer to previous context
        pronouns = {'it', 'they', 'them', 'that', 'this', 'these', 'those', 'his', 'her', 'their'}
        words = set(re.findall(r'\b\w+\b', question_lower))
        pronoun_match = words.intersection(pronouns)
        
        if pronoun_match and context["current_topic"]:
            return True
        
        # Check if question is very short (likely follow-up)
        if len(question_lower.split()) <= 3 and not question_lower.startswith(('what', 'who', 'where', 'when')):
            return True
        
        return False


# -----------------------------
# Entity Extraction and Relationship Management
# -----------------------------
class EntityExtractor:
    """Extract and manage entities from text without hardcoding"""
    
    def __init__(self):
        # Common entity patterns (no specific names)
        self.entity_patterns = {
            'PERSON': [
                r'\b([A-Z][a-z]+(?:\s+[A-Z][a-z]+)*)\b',  # Proper names
                r'\b(mr\.|mrs\.|ms\.|dr\.)\s+([A-Z][a-z]+)\b',  # Titles
            ],
            'ROLE': [
                r'\b(developer|programmer|coder|engineer|designer|creator|author|founder|director|manager|employee|staff|team)\b',
                r'\b(senior|junior|lead|principal|chief|head)\s+\w+',  # Senior developer, etc.
            ],
            'ORGANIZATION': [
                r'\b(company|organization|firm|corporation|business|enterprise|institution)\b',
                r'\b(inc\.|ltd\.|llc|co\.|corp)\b',
            ],
            'PRODUCT': [
                r'\b(product|software|app|application|system|platform|tool|service)\b',
            ],
            'CONCEPT': [
                r'\b(ai|artificial intelligence|machine learning|nlp|natural language processing)\b',
                r'\b(technology|innovation|solution|framework|methodology)\b',
            ],
            'ACTION': [
                r'\b(develop|create|build|design|implement|manage|lead|organize)\b',
                r'\b(provide|offer|deliver|support|maintain|improve)\b',
            ]
        }
        
        # Stop words to filter out
        self.stop_words = {
            'what', 'who', 'where', 'when', 'why', 'how',
            'is', 'are', 'was', 'were', 'be', 'been',
            'the', 'a', 'an', 'this', 'that', 'these', 'those',
            'your', 'my', 'our', 'their', 'his', 'her',
            'can', 'could', 'would', 'should', 'will', 'shall',
            'please', 'tell', 'me', 'you', 'about', 'does', 'do'
        }
        
    def extract_entities(self, text: str) -> Dict[str, List[str]]:
        """Extract entities from text"""
        entities = defaultdict(list)
        text_lower = text.lower()
        
        # Extract PERSON entities (proper nouns)
        words = text.split()
        for i, word in enumerate(words):
            # Check for proper nouns (capitalized words that aren't at start of sentence)
            if (word[0].isupper() and i > 0 and 
                word.lower() not in self.stop_words and
                len(word) > 1):
                
                # Check if it's part of a multi-word name
                name_parts = [word]
                for j in range(i + 1, min(i + 3, len(words))):
                    next_word = words[j]
                    if (next_word[0].isupper() and 
                        next_word.lower() not in self.stop_words):
                        name_parts.append(next_word)
                    else:
                        break
                
                if len(name_parts) > 0:
                    full_name = ' '.join(name_parts)
                    entities['PERSON'].append(full_name)
        
        # Extract other entity types
        for entity_type, patterns in self.entity_patterns.items():
            if entity_type == 'PERSON':
                continue  # Already handled
                
            for pattern in patterns:
                matches = re.finditer(pattern, text_lower, re.IGNORECASE)
                for match in matches:
                    entity = match.group(0)
                    # Filter out stop words at beginning
                    words = entity.split()
                    filtered_words = [w for w in words if w not in self.stop_words]
                    if filtered_words:
                        entities[entity_type].append(' '.join(filtered_words))
        
        # Remove duplicates and sort
        for entity_type in entities:
            entities[entity_type] = sorted(list(set(entities[entity_type])))
        
        return dict(entities)
    
    def extract_key_phrases(self, text: str) -> List[str]:
        """Extract key phrases that might indicate relationships"""
        phrases = []
        
        # Extract noun phrases with modifiers
        patterns = [
            r'\b(our|your|my|their|the)\s+(\w+\s+)?(developer|programmer|creator|author|employee|staff|team)\b',
            r'\b(\w+\s+)?(developer|programmer|creator)\s+(of|for)\s+(\w+)',
            r'\b(who|what)\s+(is|are)\s+(\w+(?:\s+\w+)*)\??',
            r'\b(how|why)\s+(does|do)\s+(\w+(?:\s+\w+)*)\s+work\??',
            r'\b(can|could)\s+you\s+(explain|describe|tell)\s+(me\s+)?about\s+(\w+(?:\s+\w+)*)',
        ]
        
        text_lower = text.lower()
        for pattern in patterns:
            matches = re.finditer(pattern, text_lower)
            for match in matches:
                phrase = match.group(0)
                # Filter out stop words
                words = [w for w in phrase.split() if w not in self.stop_words]
                if words:
                    phrases.append(' '.join(words))
        
        return phrases
    
    def build_entity_relationships(self, question: str, answer: str) -> Dict[str, List[str]]:
        """Build relationships between entities in question and answer"""
        q_entities = self.extract_entities(question)
        a_entities = self.extract_entities(answer)
        
        relationships = {}
        
        # Check if person in answer relates to role in question
        for person in a_entities.get('PERSON', []):
            for role in q_entities.get('ROLE', []):
                # Check if answer mentions this role
                answer_lower = answer.lower()
                if role.lower() in answer_lower:
                    relationships[person] = relationships.get(person, []) + [role]
        
        # Also check if answer contains roles that match question roles
        for q_role in q_entities.get('ROLE', []):
            for a_role in a_entities.get('ROLE', []):
                if q_role.lower() == a_role.lower():
                    # Find associated person in answer
                    answer_words = answer.split()
                    for i, word in enumerate(answer_words):
                        if word[0].isupper() and i > 0:  # Potential person name
                            # Look for nearby role
                            context_start = max(0, i - 3)
                            context_end = min(len(answer_words), i + 4)
                            context = ' '.join(answer_words[context_start:context_end]).lower()
                            if a_role.lower() in context:
                                person = ' '.join(answer_words[i:i+2]) if i+1 < len(answer_words) else word
                                relationships[person] = relationships.get(person, []) + [q_role]
        
        return relationships


# -----------------------------
# LLMService: Enhanced context-aware semantic retrieval
# -----------------------------
class LLMService:
    def __init__(self):
        logger.info("Loading multilingual embedding model...")
        # multilingual model chosen by you
        self.embed_model = SentenceTransformer("paraphrase-multilingual-MiniLM-L12-v2")
        logger.info("Embedding model loaded.")
        
        # Entity extractor
        self.entity_extractor = EntityExtractor()
        
        # Context manager
        self.context_manager = ContextManager(max_history=5)
        
        # Improved caching with conversation context
        self._cache_lock = threading.Lock()
        self._qa_cache = {}      # key: client_context -> dict with questions, answers, embeddings, ts
        self._entity_relationships = {}  # key: client_context -> entity relationships
        
        # Cache expiry (seconds)
        self._cache_ttl = 60 * 60  # 1 hour

        # thresholds (tunable)
        self.high_threshold = 0.62     # confident direct match
        self.mid_threshold = 0.45      # acceptable match
        self.followup_threshold = 0.55 # user question similar to last context
        self.related_threshold = 0.50  # consider QA related to last context
        
        # Entity matching boost
        self.entity_boost_factor = 0.25  # Boost for entity matches
        self.context_boost_factor = 0.20  # Boost for context relevance

    # -----------------------------
    # Internal helpers
    # -----------------------------
    def _now(self) -> float:
        return time.time()

    def _clean(self, text: str) -> str:
        if not text:
            return ""
        t = re.sub(r"\s+", " ", text).strip()
        return t

    def _ensure_cache(self, client_context: str, client_qa: List[Dict[str, str]]):
        """
        Build embeddings/cache per client_context if not present or expired.
        """
        key = client_context or "__default__"
        with self._cache_lock:
            entry = self._qa_cache.get(key)
            if entry and (self._now() - entry["ts"] < self._cache_ttl):
                return  # cached and fresh

            # build fresh cache
            questions = [self._clean(item["question"]) for item in client_qa]
            answers = [item["answer"] for item in client_qa]

            if questions:
                qa_embs = self.embed_model.encode(questions, convert_to_tensor=True)
            else:
                qa_embs = None

            self._qa_cache[key] = {
                "questions": questions,
                "answers": answers,
                "embeddings": qa_embs,
                "raw_qa": client_qa,
                "ts": self._now()
            }
            
            # Build entity relationships from Q&A pairs
            self._build_entity_relationships(key, client_qa)

    def _build_entity_relationships(self, client_context: str, client_qa: List[Dict[str, str]]):
        """Build entity relationships from Q&A pairs"""
        key = client_context or "__default__"
        relationships = defaultdict(lambda: defaultdict(list))
        
        for qa_pair in client_qa:
            question = self._clean(qa_pair["question"])
            answer = qa_pair["answer"]
            
            # Extract entities
            q_entities = self.entity_extractor.extract_entities(question)
            a_entities = self.entity_extractor.extract_entities(answer)
            
            # Extract key phrases for relationship detection
            q_phrases = self.entity_extractor.extract_key_phrases(question)
            
            # Store relationships
            # Map roles to people mentioned in answers
            for role in q_entities.get('ROLE', []):
                # Check if answer contains people
                for person in a_entities.get('PERSON', []):
                    # Verify person is actually in the answer text
                    if person in answer:
                        relationships[role]['people'].append(person)
                
                # Also check if answer mentions the role
                if role.lower() in answer.lower():
                    relationships[role]['mentioned_in_answers'].append({
                        'question': question,
                        'answer': answer
                    })
            
            # Map people to roles mentioned in questions
            for person in a_entities.get('PERSON', []):
                if person in answer:
                    for role in q_entities.get('ROLE', []):
                        relationships[person]['roles'].append(role)
            
            # Store question-answer pairs by key phrases
            for phrase in q_phrases:
                relationships['_phrases'][phrase].append({
                    'question': question,
                    'answer': answer
                })
            
            # Store topic associations
            topic = self._extract_topic(question)
            if topic:
                relationships['_topics'][topic].append({
                    'question': question,
                    'answer': answer,
                    'entities': {**q_entities, **a_entities}
                })
        
        self._entity_relationships[key] = dict(relationships)
        logger.info(f"Built entity relationships for {client_context}: {len(relationships)} entries")
    
    def _extract_topic(self, text: str) -> str:
        """Extract topic from text"""
        # Remove common question words
        stop_words = {'what', 'who', 'where', 'when', 'why', 'how', 'is', 'are', 
                     'does', 'do', 'can', 'could', 'tell', 'explain', 'describe'}
        
        words = text.lower().split()
        filtered_words = [w for w in words if w not in stop_words and len(w) > 2]
        
        if filtered_words:
            # Take last 2-3 meaningful words
            return ' '.join(filtered_words[-min(3, len(filtered_words)):])
        return ''
    
    def _find_best_match_with_context(self, user_question: str, questions: List[str], 
                                     answers: List[str], qa_embs, user_emb, 
                                     client_context: str, context_info: Dict):
        """
        Find the best match considering semantic similarity, entity relationships, and context.
        """
        if qa_embs is None:
            return None, -1.0
            
        # Get semantic similarities
        sims = util.cos_sim(user_emb, qa_embs)[0]
        
        # Extract entities from user question
        user_entities = self.entity_extractor.extract_entities(user_question)
        user_phrases = self.entity_extractor.extract_key_phrases(user_question)
        
        # Get entity relationships for this client
        relationships = self._entity_relationships.get(client_context or "__default__", {})
        
        boosted_scores = []
        
        for i, question in enumerate(questions):
            base_score = float(sims[i])
            boost = 0.0
            
            # Extract entities from database question
            q_entities = self.entity_extractor.extract_entities(question)
            
            # Boost 1: Entity matching
            entity_match_score = self._calculate_entity_match_score(
                user_entities, q_entities, relationships, answers[i]
            )
            boost += entity_match_score * self.entity_boost_factor
            
            # Boost 2: Phrase matching
            phrase_match_score = self._calculate_phrase_match_score(
                user_phrases, question, answers[i], relationships
            )
            boost += phrase_match_score * (self.entity_boost_factor * 0.5)
            
            # Boost 3: Context relevance
            context_score = self._calculate_context_relevance(
                question, answers[i], context_info, relationships
            )
            boost += context_score * self.context_boost_factor
            
            # Boost 4: Check if answer contains entities from user question
            if user_entities.get('PERSON'):
                for person in user_entities['PERSON']:
                    if person in answers[i]:
                        boost += 0.2
                        break
            
            # Boost 5: Topic continuity
            if context_info.get('current_topic'):
                topic = self._extract_topic(question)
                if topic and context_info['current_topic'].lower() in topic.lower():
                    boost += 0.15
            
            boosted_score = min(1.0, base_score + boost)
            boosted_scores.append(boosted_score)
            
            # Debug logging
            logger.debug(f"Q: {question[:50]}...")
            logger.debug(f"  Base: {base_score:.3f}, Boost: {boost:.3f}, Final: {boosted_score:.3f}")
        
        # Find best match
        if boosted_scores:
            best_idx = max(range(len(boosted_scores)), key=lambda i: boosted_scores[i])
            best_score = boosted_scores[best_idx]
            return best_idx, best_score
        
        return None, -1.0
    
    def _calculate_entity_match_score(self, user_entities: Dict, q_entities: Dict, 
                                    relationships: Dict, answer: str) -> float:
        """Calculate entity matching score"""
        score = 0.0
        
        # Check if user asks about a person and question asks about a role
        user_persons = user_entities.get('PERSON', [])
        q_roles = q_entities.get('ROLE', [])
        
        if user_persons and q_roles:
            # Check relationships database
            for role in q_roles:
                role_key = role.lower()
                if role_key in relationships:
                    related_people = relationships[role_key].get('people', [])
                    for person in user_persons:
                        if person in related_people:
                            score += 0.5
                        # Also check partial matches
                        for related_person in related_people:
                            if person.lower() in related_person.lower() or related_person.lower() in person.lower():
                                score += 0.3
        
        # Check if user asks about a role and answer mentions people
        user_roles = user_entities.get('ROLE', [])
        if user_roles:
            for role in user_roles:
                role_key = role.lower()
                if role_key in relationships:
                    # Check if this question-answer pair is in relationships
                    mentioned_pairs = relationships[role_key].get('mentioned_in_answers', [])
                    for pair in mentioned_pairs:
                        # Simple check - if answer matches
                        if pair['answer'] == answer:
                            score += 0.4
        
        return min(1.0, score)
    
    def _calculate_phrase_match_score(self, user_phrases: List[str], question: str, 
                                    answer: str, relationships: Dict) -> float:
        """Calculate phrase matching score"""
        if not user_phrases:
            return 0.0
        
        score = 0.0
        question_lower = question.lower()
        
        for phrase in user_phrases:
            phrase_lower = phrase.lower()
            
            # Check if phrase is in question
            if phrase_lower in question_lower:
                score += 0.3
            
            # Check relationships database
            if phrase_lower in relationships.get('_phrases', {}):
                related_pairs = relationships['_phrases'][phrase_lower]
                for pair in related_pairs:
                    if pair['question'] == question and pair['answer'] == answer:
                        score += 0.5
        
        return min(1.0, score)
    
    def _calculate_context_relevance(self, question: str, answer: str, 
                                   context_info: Dict, relationships: Dict) -> float:
        """Calculate relevance to current conversation context"""
        score = 0.0
        
        # Check if this QA pair shares entities with current context
        current_entities = context_info.get('recent_entities', [])
        if current_entities:
            # Extract entities from question and answer
            q_entities = self.entity_extractor.extract_entities(question)
            a_entities = self.entity_extractor.extract_entities(answer)
            
            # Combine all entities from this QA pair
            all_entities = set()
            for entity_list in q_entities.values():
                all_entities.update([f"PERSON:{e}" for e in entity_list])
            for entity_list in a_entities.values():
                all_entities.update([f"PERSON:{e}" for e in entity_list])
            
            # Check for entity overlap
            overlap = all_entities.intersection(current_entities)
            if overlap:
                score += 0.3 * (len(overlap) / max(len(current_entities), 1))
        
        # Check if this QA pair is about the current topic
        current_topic = context_info.get('current_topic')
        if current_topic:
            question_lower = question.lower()
            answer_lower = answer.lower()
            
            # Check if topic appears in question or answer
            if current_topic.lower() in question_lower or current_topic.lower() in answer_lower:
                score += 0.4
            
            # Check topic relationships
            topic_key = current_topic.lower()
            if topic_key in relationships.get('_topics', {}):
                # This QA pair is related to current topic
                score += 0.3
        
        # Check context window for follow-up relevance
        if context_info.get('is_follow_up'):
            context_window = context_info.get('context_window', [])
            for context_item in context_window:
                # Check if this answer provides more detail about previous topic
                prev_question = context_item.get('question', '').lower()
                prev_info = context_item.get('key_info', [])
                
                # Check if question is related to previous context
                if any(keyword in question.lower() for keyword in prev_question.split()[-2:]):
                    score += 0.2
                
                # Check if answer expands on previous information
                for info in prev_info:
                    if any(word in answer.lower() for word in info.lower().split()[-3:]):
                        score += 0.3
        
        return min(1.0, score)

    # -----------------------------
    # Public method - Main logic with enhanced context handling
    # -----------------------------
    def generate_answer(
        self,
        user_question: str,
        client_qa: List[Dict[str, str]],
        client_context: str
    ) -> Tuple[str, bool]:

        # basic checks
        if not user_question:
            return ("I couldn't understand your question.", False)

        # small generic chit-chat handling — don't count hits
        if is_generic_short(user_question):
            return ("Hello! Ask me anything about this organization and I'll answer from its information.", False)

        # ensure cached embeddings for this client
        key = client_context or "__default__"
        self._ensure_cache(key, client_qa)
        cache_entry = self._qa_cache.get(key)
        
        if not cache_entry or not cache_entry["questions"]:
            return ("I don't have information for this client yet.", False)

        questions = cache_entry["questions"]
        answers = cache_entry["answers"]
        qa_embs = cache_entry["embeddings"]
        
        # Get context information
        context_info = self.context_manager.get_relevant_context(key, user_question)
        
        # compute user embedding
        user_q_clean = self._clean(user_question)
        user_emb = self.embed_model.encode(user_q_clean, convert_to_tensor=True)
        
        logger.info(f"User question: '{user_q_clean}'")
        logger.info(f"Context: current_topic='{context_info.get('current_topic')}', "
                   f"is_follow_up={context_info.get('is_follow_up')}")
        
        # Extract entities from user question
        user_entities = self.entity_extractor.extract_entities(user_q_clean)
        if user_entities:
            logger.info(f"User entities: {user_entities}")
        
        # Find best match with context consideration
        best_idx, best_score = self._find_best_match_with_context(
            user_q_clean, questions, answers, qa_embs, user_emb, 
            key, context_info
        )
        
        if best_idx is not None:
            logger.info(f"Best match: '{questions[best_idx]}' with score: {best_score:.3f}")
            
            # Determine if we should accept this answer
            if best_score >= self.high_threshold or (best_score >= self.mid_threshold):
                answer = answers[best_idx]
                matched_question = questions[best_idx]
                
                # Update conversation context
                self.context_manager.update_context(
                    key, user_q_clean, matched_question, answer, user_entities
                )
                
                logger.info(f"Updated context with topic: '{context_info.get('current_topic')}'")
                return (answer, True)
        
        # If we reach here, no good match was found
        logger.info("No acceptable match found")
        return ("I don't have information about that.", False)


# create instance for import
llm_service = LLMService()
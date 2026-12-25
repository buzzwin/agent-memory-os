"""
Core memory classes for Agent Memory OS

Provides MemoryManager for managing episodic, semantic, and temporal memory across AI agents.
"""

import os
import sys
from datetime import datetime
from typing import Dict, List, Optional, Any

# Load environment variables from .env file
try:
    from dotenv import load_dotenv
    load_dotenv()
except ImportError:
    # dotenv not installed, continue without it
    pass

from .models import MemoryEntry, MemoryType
from .store.store_factory import StoreFactory
from .store.sqlite_store import SQLiteStore
from .store.pinecone_store import PineconeStore
from .utils.embedding_utils import generate_embedding


class MemoryManager:
    """Main memory management class for Agent Memory OS"""
    
    def __init__(self, store_type: Optional[str] = None, **store_kwargs):
        """
        Initialize memory manager
        
        Args:
            store_type: Type of store ('sqlite', 'pinecone', or None for auto-detect)
            **store_kwargs: Additional arguments for the store (e.g., db_path for SQLite)
        """
        self._store = StoreFactory.create_store(store_type, **store_kwargs)
        # Set store type based on the actual store created
        if isinstance(self._store, SQLiteStore):
            self.store_type = "sqlite"
        elif isinstance(self._store, PineconeStore):
            self.store_type = "pinecone"
        else:
            self.store_type = "unknown"
        
    def add_memory(self, content: str, memory_type: MemoryType = MemoryType.EPISODIC,
                   agent_id: Optional[str] = None, session_id: Optional[str] = None,
                   metadata: Optional[Dict[str, Any]] = None,
                   importance: Optional[float] = None, tags: Optional[list] = None) -> MemoryEntry:
        """
        Add a new memory entry
        
        Args:
            content: The memory content
            memory_type: Type of memory
            agent_id: ID of the agent creating the memory
            session_id: Session identifier
            metadata: Additional metadata
            importance: Importance score (0-10)
            tags: List of tags
        Returns:
            Created MemoryEntry
        """
        memory = MemoryEntry(
            content=content,
            memory_type=memory_type,
            agent_id=agent_id,
            session_id=session_id,
            metadata=metadata or {}
        )
        if importance is not None:
            memory.importance = importance
        if tags is not None:
            memory.tags = tags
        # Generate embedding for semantic search
        try:
            memory.embedding = generate_embedding(content)
        except Exception as e:
            print(f"Warning: Could not generate embedding: {e}", file=sys.stderr)
        # Store in backend
        success = self._store.save_memory(memory)
        if not success:
            print(f"Warning: Could not save memory to store: {memory.id}", file=sys.stderr)
        return memory
    
    def search_memory(self, query: str, memory_type: Optional[MemoryType] = None,
                     limit: int = 10, agent_id: Optional[str] = None,
                     min_importance: Optional[float] = None,
                     tags: Optional[List[str]] = None) -> List[MemoryEntry]:
        """
        Search for memories by semantic similarity
        
        Args:
            query: Search query
            memory_type: Filter by memory type
            limit: Maximum number of results
            agent_id: Filter by agent ID
            min_importance: Keep memories with at least this importance
            tags: Keep memories with at least one of these tags
            
        Returns:
            List of relevant MemoryEntry objects
        """
        # Stores cannot filter on importance or tags, so apply the limit after
        # filtering here. Otherwise matches beyond the first page are lost.
        filtered = min_importance is not None or bool(tags)
        memories = self._store.search_memories(
            query=query,
            memory_type=memory_type,
            agent_id=agent_id,
            limit=10000 if filtered else limit
        )
        if min_importance is not None:
            memories = [m for m in memories if m.importance >= min_importance]
        if tags:
            memories = [m for m in memories if set(tags) & set(m.tags)]
        return memories[:limit]
    
    def get_episodic_memories(self, agent_id: Optional[str] = None,
                             session_id: Optional[str] = None,
                             limit: int = 50) -> List[MemoryEntry]:
        """
        Get episodic memories for an agent or session
        
        Args:
            agent_id: Filter by agent ID
            session_id: Filter by session ID
            limit: Maximum number of results
            
        Returns:
            List of episodic MemoryEntry objects
        """
        return self._store.search_memories(
            memory_type=MemoryType.EPISODIC,
            agent_id=agent_id,
            session_id=session_id,
            limit=limit
        )
    
    def get_timeline(self, agent_id: Optional[str] = None,
                    start_time: Optional[datetime] = None,
                    end_time: Optional[datetime] = None,
                    limit: int = 100) -> List[MemoryEntry]:
        """
        Get temporal timeline of memories
        
        Args:
            agent_id: Filter by agent ID
            start_time: Start of time range
            end_time: End of time range
            limit: Maximum number of results
            
        Returns:
            List of MemoryEntry objects in chronological order
        """
        return self._store.get_timeline(
            agent_id=agent_id,
            start_time=start_time,
            end_time=end_time,
            limit=limit
        )
    
    def get_memory(self, memory_id: str) -> Optional[MemoryEntry]:
        """
        Get a specific memory by ID
        
        Args:
            memory_id: ID of the memory to retrieve
            
        Returns:
            MemoryEntry if found, None otherwise
        """
        return self._store.get_memory(memory_id)
    
    def get_all_memories(self) -> List[MemoryEntry]:
        """
        Get all memories in the system
        
        Returns:
            List of all MemoryEntry objects
        """
        return self._store.search_memories(limit=10000)  # Large limit to get all
    
    def get_memory_stats(self, memory_type: Optional[MemoryType] = None,
                         agent_id: Optional[str] = None) -> Dict[str, Any]:
        """
        Count stored memories by type, agent, and importance
        
        Args:
            memory_type: Only count this memory type
            agent_id: Only count this agent's memories
        """
        memories = self._store.search_memories(
            memory_type=memory_type, agent_id=agent_id, limit=10000
        )
        stats: Dict[str, Any] = {
            "total_memories": len(memories),
            "by_type": {},
            "by_agent": {},
            "importance_distribution": {"low": 0, "medium": 0, "high": 0},
        }
        for memory in memories:
            type_name = memory.memory_type.value
            stats["by_type"][type_name] = stats["by_type"].get(type_name, 0) + 1
            agent = memory.agent_id or "unknown"
            stats["by_agent"][agent] = stats["by_agent"].get(agent, 0) + 1
            level = "low" if memory.importance <= 3 else "medium" if memory.importance <= 7 else "high"
            stats["importance_distribution"][level] += 1
        return stats
    
    def get_memories_by_agent(self, agent_id: str, limit: int = 50) -> List[MemoryEntry]:
        """
        Get all memories for a specific agent
        
        Args:
            agent_id: ID of the agent
            limit: Maximum number of results
            
        Returns:
            List of MemoryEntry objects for the agent
        """
        return self._store.search_memories(agent_id=agent_id, limit=limit)
    
    def update_memory(self, memory_id: str, **kwargs) -> Optional[MemoryEntry]:
        """
        Update an existing memory
        
        Args:
            memory_id: ID of the memory to update
            **kwargs: Fields to update (content, memory_type, metadata, importance, tags)
            
        Returns:
            Updated MemoryEntry if successful, None otherwise
        """
        # Get existing memory
        memory = self.get_memory(memory_id)
        if not memory:
            return None
        
        # Update fields
        if 'content' in kwargs:
            memory.content = kwargs['content']
        if 'memory_type' in kwargs:
            memory.memory_type = kwargs['memory_type']
        if 'metadata' in kwargs:
            memory.metadata = kwargs['metadata']
        if 'importance' in kwargs:
            memory.importance = kwargs['importance']
        if 'tags' in kwargs:
            memory.tags = kwargs['tags']
        
        # Regenerate embedding if content changed
        if 'content' in kwargs:
            try:
                memory.embedding = generate_embedding(memory.content)
            except Exception as e:
                print(f"Warning: Could not regenerate embedding: {e}", file=sys.stderr)
        
        # Save updated memory
        success = self._store.save_memory(memory)
        return memory if success else None
    
    def delete_memory(self, memory_id: str) -> bool:
        """
        Delete a memory by ID
        
        Args:
            memory_id: ID of the memory to delete
            
        Returns:
            True if successful, False otherwise
        """
        return self._store.delete_memory(memory_id)

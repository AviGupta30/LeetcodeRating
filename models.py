from sqlalchemy import Column, Integer, String, Float, DateTime, ForeignKey
from database import Base

class Contest(Base):
    __tablename__ = "contests"
    
    id = Column(String, primary_key=True) # e.g., "weekly-contest-390"
    start_time = Column(DateTime)

class User(Base):
    __tablename__ = "users"
    
    handle = Column(String, primary_key=True) # LeetCode username
    current_rating = Column(Float)
    contest_count = Column(Integer) # Total contests participated in prior to a target contest.

class ContestResult(Base):
    __tablename__ = "contest_results"
    
    id = Column(Integer, primary_key=True)
    contest_id = Column(String, ForeignKey("contests.id"))
    handle = Column(String, ForeignKey("users.handle"))
    old_rating = Column(Float)
    actual_rank = Column(Integer)
    new_rating = Column(Float)

from datetime import datetime
from typing import Optional
from sqlalchemy import String, Integer, BigInteger, Boolean, DateTime, ForeignKey, Text, JSON, func
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column, relationship
from bot.db.session import Base


class Player(Base):
    __tablename__ = "players"

    user_id: Mapped[int] = mapped_column(BigInteger, primary_key=True)
    nickname: Mapped[Optional[str]] = mapped_column(String(100), nullable=True)
    nickname_lower: Mapped[Optional[str]] = mapped_column(String(100), unique=True, index=True, nullable=True)
    club: Mapped[Optional[str]] = mapped_column(String(50), nullable=True)
    player_level: Mapped[int] = mapped_column(Integer, default=1)
    player_xp: Mapped[int] = mapped_column(Integer, default=0)
    fish: Mapped[int] = mapped_column(Integer, default=200)
    catnip: Mapped[int] = mapped_column(Integer, default=50)
    whiskers: Mapped[int] = mapped_column(Integer, default=50)
    scrap: Mapped[int] = mapped_column(Integer, default=0)
    energy: Mapped[float] = mapped_column(default=100.0)
    energy_cap: Mapped[int] = mapped_column(Integer, default=100)
    last_updated: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    wipe_count: Mapped[int] = mapped_column(Integer, default=0)
    total_raids: Mapped[int] = mapped_column(Integer, default=0)
    has_seen_intro: Mapped[bool] = mapped_column(Boolean, default=False)
    starter_picked: Mapped[bool] = mapped_column(Boolean, default=False)
    easter_used: Mapped[bool] = mapped_column(Boolean, default=False)
    shop_last_rotation: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True), nullable=True)
    state_json: Mapped[Optional[dict]] = mapped_column(JSON, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())

    companions: Mapped[list["Companion"]] = relationship(back_populates="player", cascade="all, delete-orphan")
    npcs: Mapped[list["NPC"]] = relationship(back_populates="player", cascade="all, delete-orphan")
    inventory: Mapped[list["InventoryItem"]] = relationship(back_populates="player", cascade="all, delete-orphan")
    active_raids: Mapped[list["ActiveRaid"]] = relationship(back_populates="player", cascade="all, delete-orphan")
    transactions: Mapped[list["Transaction"]] = relationship(back_populates="player", cascade="all, delete-orphan")


class Companion(Base):
    __tablename__ = "companions"

    id: Mapped[str] = mapped_column(String(100), primary_key=True)
    user_id: Mapped[int] = mapped_column(BigInteger, ForeignKey("players.user_id"))
    template_id: Mapped[str] = mapped_column(String(100))
    name: Mapped[str] = mapped_column(String(100))
    rarity: Mapped[str] = mapped_column(String(50))
    image: Mapped[str] = mapped_column(String(10))
    level: Mapped[int] = mapped_column(Integer, default=1)
    xp: Mapped[int] = mapped_column(Integer, default=0)
    hp: Mapped[int] = mapped_column(Integer, default=100)
    max_hp: Mapped[int] = mapped_column(Integer, default=100)
    fatigue: Mapped[float] = mapped_column(default=0.0)
    wounded: Mapped[bool] = mapped_column(Boolean, default=False)
    wound_ends_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True), nullable=True)
    injuries: Mapped[int] = mapped_column(Integer, default=0)
    is_owner: Mapped[bool] = mapped_column(Boolean, default=False)
    premium: Mapped[bool] = mapped_column(Boolean, default=False)
    alive: Mapped[bool] = mapped_column(Boolean, default=True)
    cost_fish: Mapped[int] = mapped_column(Integer, default=0)
    cost_catnip: Mapped[int] = mapped_column(Integer, default=0)
    stats: Mapped[dict] = mapped_column(JSON, default={})
    premium_debuff_ends_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())

    player: Mapped["Player"] = relationship(back_populates="companions")


class NPC(Base):
    __tablename__ = "npcs"

    id: Mapped[str] = mapped_column(String(100), primary_key=True)
    user_id: Mapped[int] = mapped_column(BigInteger, ForeignKey("players.user_id"))
    template_id: Mapped[str] = mapped_column(String(100))
    name: Mapped[str] = mapped_column(String(100))
    image: Mapped[str] = mapped_column(String(10))
    hired_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    salary_per_day: Mapped[int] = mapped_column(Integer)
    bonus_str: Mapped[int] = mapped_column(Integer, default=0)
    bonus_loot_pct: Mapped[int] = mapped_column(Integer, default=0)
    bonus_energy_cap: Mapped[int] = mapped_column(Integer, default=0)
    bonus_sell_pct: Mapped[int] = mapped_column(Integer, default=0)
    secret_room_chance: Mapped[float] = mapped_column(default=0.0)
    temp_npc_chance: Mapped[float] = mapped_column(default=0.0)
    on_leave: Mapped[bool] = mapped_column(Boolean, default=False)
    leave_ends_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True), nullable=True)
    debt: Mapped[int] = mapped_column(Integer, default=0)

    player: Mapped["Player"] = relationship(back_populates="npcs")


class InventoryItem(Base):
    __tablename__ = "inventory"

    id: Mapped[str] = mapped_column(String(100), primary_key=True)
    user_id: Mapped[int] = mapped_column(BigInteger, ForeignKey("players.user_id"))
    item_id: Mapped[str] = mapped_column(String(100))
    name: Mapped[str] = mapped_column(String(100))
    type: Mapped[str] = mapped_column(String(50))
    amount: Mapped[int] = mapped_column(Integer, default=1)
    image: Mapped[Optional[str]] = mapped_column(String(10), nullable=True)

    player: Mapped["Player"] = relationship(back_populates="inventory")


class ActiveRaid(Base):
    __tablename__ = "active_raids"

    id: Mapped[str] = mapped_column(String(100), primary_key=True)
    user_id: Mapped[int] = mapped_column(BigInteger, ForeignKey("players.user_id"))
    location_id: Mapped[str] = mapped_column(String(100))
    status: Mapped[str] = mapped_column(String(50), default="active")
    started_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    expires_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True), nullable=True)
    result: Mapped[Optional[dict]] = mapped_column(JSON, nullable=True)

    player: Mapped["Player"] = relationship(back_populates="active_raids")


class Transaction(Base):
    __tablename__ = "transactions"

    id: Mapped[str] = mapped_column(String(100), primary_key=True)
    user_id: Mapped[int] = mapped_column(BigInteger, ForeignKey("players.user_id"))
    idempotency_key: Mapped[str] = mapped_column(String(200), unique=True, index=True)
    type: Mapped[str] = mapped_column(String(50))
    amount: Mapped[int] = mapped_column(Integer, default=0)
    currency: Mapped[str] = mapped_column(String(20))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())

    player: Mapped["Player"] = relationship(back_populates="transactions")


class Promocode(Base):
    __tablename__ = "promocodes"

    code: Mapped[str] = mapped_column(String(50), primary_key=True)
    reward_fish: Mapped[int] = mapped_column(Integer, default=0)
    reward_catnip: Mapped[int] = mapped_column(Integer, default=0)
    reward_whiskers: Mapped[int] = mapped_column(Integer, default=0)
    max_uses: Mapped[int] = mapped_column(Integer, default=10)
    uses_count: Mapped[int] = mapped_column(Integer, default=0)
    active: Mapped[bool] = mapped_column(Boolean, default=True)
    extra_rewards: Mapped[Optional[dict]] = mapped_column(JSON, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


class PromocodeUsage(Base):
    __tablename__ = "promocode_usages"

    id: Mapped[str] = mapped_column(String(120), primary_key=True)
    code: Mapped[str] = mapped_column(String(50), index=True)
    user_id: Mapped[int] = mapped_column(BigInteger, index=True)
    used_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


class ClanState(Base):
    __tablename__ = "clan_states"

    clan_id: Mapped[str] = mapped_column(String(50), primary_key=True)
    leader_id: Mapped[Optional[int]] = mapped_column(BigInteger, nullable=True)
    selected_locations: Mapped[list] = mapped_column(JSON, default=list)
    fortifications: Mapped[dict] = mapped_column(JSON, default=dict)
    weekly_score: Mapped[int] = mapped_column(Integer, default=0)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


class ClanMemberContribution(Base):
    __tablename__ = "clan_contributions"

    id: Mapped[str] = mapped_column(String(120), primary_key=True)
    clan_id: Mapped[str] = mapped_column(String(50), index=True)
    user_id: Mapped[int] = mapped_column(BigInteger, index=True)
    score: Mapped[int] = mapped_column(Integer, default=0)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


class ClanBoss(Base):
    __tablename__ = "clan_bosses"

    clan_id: Mapped[str] = mapped_column(String(50), primary_key=True)
    boss_level: Mapped[int] = mapped_column(Integer, default=1)
    hp: Mapped[int] = mapped_column(Integer, default=3500)
    max_hp: Mapped[int] = mapped_column(Integer, default=3500)
    spawned_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    expires_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True), nullable=True)
    next_spawn_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True), nullable=True)
    cooldown_reset_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True), nullable=True)
    damage_log: Mapped[dict] = mapped_column(JSON, default=dict)
    last_hit_at: Mapped[dict] = mapped_column(JSON, default=dict)


class ClanRaidJob(Base):
    __tablename__ = "clan_raid_jobs"

    id: Mapped[str] = mapped_column(String(120), primary_key=True)
    user_id: Mapped[int] = mapped_column(BigInteger, index=True)
    clan_id: Mapped[str] = mapped_column(String(50), index=True)
    location_id: Mapped[str] = mapped_column(String(50))
    sent_power: Mapped[int] = mapped_column(Integer, default=0)
    sent_pct: Mapped[int] = mapped_column(Integer, default=50)
    team_luck: Mapped[int] = mapped_column(Integer, default=0)
    started_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    finishes_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    status: Mapped[str] = mapped_column(String(30), default="active", index=True)


class Feedback(Base):
    __tablename__ = "feedback"

    id: Mapped[str] = mapped_column(String(120), primary_key=True)
    user_id: Mapped[int] = mapped_column(BigInteger, index=True)
    nickname: Mapped[Optional[str]] = mapped_column(String(100), nullable=True)
    text: Mapped[str] = mapped_column(Text)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


class SystemMeta(Base):
    __tablename__ = "system_meta"

    key: Mapped[str] = mapped_column(String(100), primary_key=True)
    value: Mapped[Optional[dict]] = mapped_column(JSON, nullable=True)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())

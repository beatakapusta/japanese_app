"""Discord bot motywujący do nauki WaniKani.

Funkcje:
- /status, /plan, /predict, /stats, /streak, /motivation - slash commandy
- Codzienna wiadomość rano (plan dnia + motywacja)
- Codzienna wiadomość wieczór (podsumowanie + przypomnienie o niezałatwionych recenzjach)
- Snapshoty co 6h zapisywane do SQLite

Zapytania do WaniKani są synchroniczne (requests) i przy dużym koncie trwają
dziesiątki sekund - zawsze puszczamy je przez `asyncio.to_thread`, żeby nie
blokować pętli zdarzeń discord.py (heartbeat, inne komendy).
"""
from __future__ import annotations

import asyncio
import logging
import os
from datetime import datetime, time, timedelta, timezone
from pathlib import Path

import discord
from discord import app_commands
from discord.ext import commands, tasks

from ..config import CACHE_DIR, load_config
from ..progress import (
    LevelPrediction,
    ProgressStore,
    Snapshot,
    VelocityStats,
    build_daily_plan,
    build_weekly_plan,
    predict_level_completion,
    take_snapshot,
    velocity,
)
from ..translator import WaniKaniClient
from .messages import (
    contextual_motivation,
    random_congrats,
    random_push,
    random_quote,
)

log = logging.getLogger(__name__)


class OwnerOnlyTree(app_commands.CommandTree):
    """Komendy pokazują postęp właścicielki i zużywają jej limit WaniKani - tylko dla niej."""

    async def interaction_check(self, interaction: discord.Interaction) -> bool:
        if interaction.user.id == interaction.client.owner_user_id:
            return True
        await interaction.response.send_message("Ten bot odpowiada tylko swojej właścicielce.", ephemeral=True)
        return False


class WaniKaniBot(commands.Bot):
    def __init__(
        self,
        wk: WaniKaniClient,
        store: ProgressStore,
        owner_user_id: int,
        guild_id: int | None,
        assistant_name: str = "Dango sensei",
        assistant_title: str = "Twój asystent nauki japońskiego",
        assistant_emoji: str = "🦊",
        morning_hour: int = 8,
        evening_hour: int = 20,
    ):
        intents = discord.Intents.default()
        intents.message_content = False
        super().__init__(command_prefix="!", intents=intents, tree_cls=OwnerOnlyTree)
        self.wk = wk
        self.store = store
        self.owner_user_id = owner_user_id
        self.guild_obj = discord.Object(id=guild_id) if guild_id else None
        self.assistant_name = assistant_name
        self.assistant_title = assistant_title
        self.assistant_emoji = assistant_emoji
        self.morning_hour = morning_hour
        self.evening_hour = evening_hour
        self._registered = False

    @property
    def signature(self) -> str:
        return f"{self.assistant_emoji} {self.assistant_name} - {self.assistant_title}".strip(" -")

    async def setup_hook(self) -> None:
        register_commands(self)
        if self.guild_obj:
            self.tree.copy_global_to(guild=self.guild_obj)
            await self.tree.sync(guild=self.guild_obj)
        else:
            await self.tree.sync()
        log.info("Slash commandy zsynchronizowane.")

        self.snapshot_task.start()
        self.morning_ping.start()
        self.evening_ping.start()

    async def on_ready(self):
        log.info("Zalogowano jako %s (id=%s)", self.user, self.user.id if self.user else "?")
        log.info("Asystent: %s %s", self.assistant_emoji, self.assistant_name)
        try:
            await self.wait_until_ready()
            user = await self.fetch_user(self.owner_user_id)
            log.info("Owner: %s (%s)", user.name, user.id)
        except Exception as exc:  # noqa: BLE001
            log.warning("Nie znaleziono owner_user_id %s: %s", self.owner_user_id, exc)

    async def dm_owner(self, *, content: str | None = None, embed: discord.Embed | None = None) -> None:
        try:
            user = await self.fetch_user(self.owner_user_id)
            await user.send(content=content, embed=embed)
        except Exception as exc:  # noqa: BLE001
            log.warning("Nie udało się wysłać DM: %s", exc)

    async def collect(
        self, *, save: bool
    ) -> tuple[Snapshot, LevelPrediction, VelocityStats | None]:
        """Pobiera stan z WaniKani (w wątku), predykcje i tempo z historii.

        `save=True` tylko dla zaplanowanych snapshotów - komendy nie dopisują
        rekordów, żeby nie przekrzywiać statystyk.
        """

        def work():
            snap = take_snapshot(self.wk)
            if save:
                self.store.insert_snapshot(snap.to_dict())
            pred = predict_level_completion(self.wk, user_level=snap.level, accuracy=snap.accuracy)
            history = self.store.snapshots_since(
                (datetime.now(timezone.utc) - timedelta(days=14)).isoformat()
            )
            return snap, pred, (velocity(history) if history else None)

        return await asyncio.to_thread(work)

    @tasks.loop(hours=6)
    async def snapshot_task(self):
        try:
            snap = await asyncio.to_thread(take_snapshot, self.wk)
            await asyncio.to_thread(self.store.insert_snapshot, snap.to_dict())
            log.info("Snapshot zapisany: lvl=%s appr=%s", snap.level, snap.apprentice_count)
        except Exception as exc:  # noqa: BLE001
            log.error("Snapshot nie powiódł się: %s", exc)

    @snapshot_task.before_loop
    async def _before_snapshot(self):
        await self.wait_until_ready()

    @tasks.loop(time=time(hour=8, tzinfo=timezone.utc))
    async def morning_ping(self):
        await self._send_daily_message(morning=True)

    @tasks.loop(time=time(hour=20, tzinfo=timezone.utc))
    async def evening_ping(self):
        await self._send_daily_message(morning=False)

    @morning_ping.before_loop
    @evening_ping.before_loop
    async def _before_pings(self):
        await self.wait_until_ready()

    async def _send_daily_message(self, *, morning: bool):
        try:
            snap, pred, v = await self.collect(save=True)
            if morning:
                note = contextual_motivation(
                    snap.apprentice_count,
                    snap.reviews_available,
                    v.streak_days if v else 0,
                    v.on_track if v else False,
                )
                plan = build_daily_plan(snap.to_dict(), pred, v, note)
                embed = _morning_embed(self, snap, plan, pred, v)
            else:
                embed = _evening_embed(self, snap, pred, v)
            await self.dm_owner(embed=embed)
        except Exception as exc:  # noqa: BLE001
            log.error("Nie udało się wysłać dziennej wiadomości: %s", exc)


def register_commands(bot: WaniKaniBot) -> None:
    @bot.tree.error
    async def on_command_error(
        interaction: discord.Interaction, error: app_commands.AppCommandError
    ):
        log.error("Komenda /%s nie powiodła się: %s", interaction.command and interaction.command.name, error)
        msg = f"Coś poszło nie tak: {getattr(error, 'original', error)}"
        if interaction.response.is_done():
            await interaction.followup.send(msg, ephemeral=True)
        else:
            await interaction.response.send_message(msg, ephemeral=True)

    @bot.tree.command(name="status", description="Twój aktualny status WaniKani.")
    async def status_cmd(interaction: discord.Interaction):
        await interaction.response.defer(thinking=True, ephemeral=True)
        snap, pred, v = await bot.collect(save=False)
        embed = _status_embed(bot, snap, pred, v)
        await interaction.followup.send(embed=embed, ephemeral=True)

    @bot.tree.command(name="plan", description="Plan na dziś (lub na tydzień).")
    @app_commands.describe(zakres="dzień (domyślnie) lub tydzień")
    async def plan_cmd(interaction: discord.Interaction, zakres: str = "dzień"):
        await interaction.response.defer(thinking=True, ephemeral=True)
        snap, pred, v = await bot.collect(save=False)
        if zakres.lower().startswith("tydz"):
            wp = build_weekly_plan(snap.to_dict(), pred, v)
            embed = _weekly_plan_embed(bot, wp, pred)
        else:
            note = contextual_motivation(
                snap.apprentice_count,
                snap.reviews_available,
                v.streak_days if v else 0,
                v.on_track if v else False,
            )
            dp = build_daily_plan(snap.to_dict(), pred, v, note)
            embed = _daily_plan_embed(bot, dp, pred)
        await interaction.followup.send(embed=embed, ephemeral=True)

    @bot.tree.command(name="predict", description="Predykcja końca poziomu.")
    async def predict_cmd(interaction: discord.Interaction):
        await interaction.response.defer(thinking=True, ephemeral=True)
        _, pred, _ = await bot.collect(save=False)
        embed = discord.Embed(
            title=f"Predykcja końca poziomu {pred.level}",
            color=0xEC4899,
        )
        embed.add_field(
            name="ETA",
            value=f"{pred.human_eta()}\n"
                  f"({pred.eta_at.strftime('%Y-%m-%d %H:%M UTC') if pred.eta_at else 'brak danych'})",
            inline=False,
        )
        embed.add_field(name="Kanji w poziomie", value=str(pred.kanji_total), inline=True)
        embed.add_field(name="Zaliczone (Guru+)", value=str(pred.kanji_passed), inline=True)
        embed.add_field(name="Do progu 90%", value=str(pred.kanji_needed), inline=True)
        embed.add_field(name="Pewność predykcji", value=pred.confidence, inline=True)
        if pred.blocked_by_locked:
            embed.add_field(
                name="Zablokowane kluczami",
                value=f"{pred.blocked_by_locked} - zacznij od kluczy!",
                inline=False,
            )
        embed.set_footer(text=bot.signature)
        await interaction.followup.send(embed=embed, ephemeral=True)

    @bot.tree.command(name="stats", description="Statystyki ostatnich 7 dni.")
    async def stats_cmd(interaction: discord.Interaction):
        await interaction.response.defer(thinking=True, ephemeral=True)
        history = bot.store.snapshots_since(
            (datetime.now(timezone.utc) - timedelta(days=7)).isoformat()
        )
        if len(history) < 2:
            await interaction.followup.send(
                "Za mało snapshotów do statystyk - bot zbiera dane co 6h, "
                "wróć za dzień-dwa.",
                ephemeral=True,
            )
            return
        v = velocity(history)
        embed = discord.Embed(title="Statystyki 7 dni", color=0x0EA5E9)
        embed.add_field(name="Recenzje/dzień", value=str(v.avg_reviews_done_per_day), inline=True)
        embed.add_field(name="Lekcje/dzień", value=str(v.avg_lessons_done_per_day), inline=True)
        embed.add_field(
            name="Apprentice -> Guru/dzień",
            value=str(v.avg_apprentice_to_guru_per_day),
            inline=True,
        )
        if v.accuracy_meaning is not None:
            embed.add_field(name="Skuteczność znaczeń", value=f"{v.accuracy_meaning * 100:.0f}%", inline=True)
        if v.accuracy_reading is not None:
            embed.add_field(name="Skuteczność czytań", value=f"{v.accuracy_reading * 100:.0f}%", inline=True)
        embed.add_field(name="Streak", value=f"{v.streak_days} dni", inline=True)
        embed.add_field(
            name="Ocena",
            value="Idziesz dobrze!" if v.on_track else "Można trochę szybciej.",
            inline=False,
        )
        embed.set_footer(text=bot.signature)
        await interaction.followup.send(embed=embed, ephemeral=True)

    @bot.tree.command(name="streak", description="Twój aktualny streak.")
    async def streak_cmd(interaction: discord.Interaction):
        history = bot.store.snapshots_since(
            (datetime.now(timezone.utc) - timedelta(days=60)).isoformat()
        )
        if not history:
            await interaction.response.send_message(
                "Brak snapshotów - poczekaj dzień.", ephemeral=True
            )
            return
        v = velocity(history)
        msg = f"Streak: **{v.streak_days} dni**\n"
        if v.streak_days == 0:
            msg += "Nie poddawaj się - jeden dzień przerwy nic nie psuje. " + random_push()
        elif v.streak_days >= 30:
            msg += f"Niesamowite tempo! {random_congrats()}"
        else:
            msg += random_quote()
        msg += f"\n\n_— {bot.assistant_emoji} {bot.assistant_name}_"
        await interaction.response.send_message(msg, ephemeral=True)

    @bot.tree.command(name="motivation", description="Dawka motywacji na chwilę słabości.")
    async def motivation_cmd(interaction: discord.Interaction):
        msg = f"{random_quote()}\n\n_— {bot.assistant_emoji} {bot.assistant_name}_"
        await interaction.response.send_message(msg, ephemeral=True)

    @bot.tree.command(name="whoami", description="Kim jestem? - Twój asystent się przedstawia.")
    async def whoami_cmd(interaction: discord.Interaction):
        embed = discord.Embed(
            title=f"{bot.assistant_emoji} Hajimemashite, jestem {bot.assistant_name}",
            description=bot.assistant_title,
            color=0xEC4899,
        )
        embed.add_field(
            name="Co dla Ciebie robię",
            value=(
                "- monitoruję Twój postęp WaniKani co 6h\n"
                "- rano podsyłam plan dnia z motywacją\n"
                "- wieczorem przypominam o zalegających recenzjach\n"
                "- liczę ETA Twojego poziomu i co tydzień proponuję cele"
            ),
            inline=False,
        )
        embed.add_field(
            name="Komendy",
            value="`/status` `/plan` `/predict` `/stats` `/streak` `/motivation`",
            inline=False,
        )
        embed.add_field(
            name="Zmiana imienia",
            value="Edytuj `.env` -> `ASSISTANT_NAME`, `ASSISTANT_TITLE`, `ASSISTANT_EMOJI`, "
                  "potem zrestartuj bota.",
            inline=False,
        )
        embed.set_footer(text=bot.signature)
        await interaction.response.send_message(embed=embed, ephemeral=True)


def _format_srs(snap) -> str:
    return (
        f"Apprentice: **{snap.apprentice_count}** / "
        f"Guru: **{snap.guru_count}** / "
        f"Master: **{snap.master_count}** / "
        f"Enlightened: **{snap.enlightened_count}** / "
        f"Burned: **{snap.burned_count}**"
    )


def _morning_embed(bot: "WaniKaniBot", snap, plan, pred, v):
    embed = discord.Embed(
        title=f"おはよう! {bot.assistant_emoji} {bot.assistant_name} przedstawia plan na {plan.date}",
        description=plan.motivational_note,
        color=0xFB7185,
    )
    embed.add_field(name="Poziom", value=f"WaniKani **{snap.level}**", inline=True)
    embed.add_field(name="Recenzje", value=f"{plan.reviews_to_clear} czeka", inline=True)
    embed.add_field(
        name="Nowe lekcje (rekomendacja)",
        value=f"{plan.recommended_lessons}",
        inline=True,
    )
    embed.add_field(
        name="ETA poziomu",
        value=f"{pred.human_eta()} (pewność: {pred.confidence})",
        inline=False,
    )
    if plan.actions:
        embed.add_field(
            name="Plan na dziś",
            value="\n".join(f"- {a}" for a in plan.actions),
            inline=False,
        )
    embed.set_footer(text=f"~{plan.estimated_time_min} min  ·  {bot.signature}")
    return embed


def _evening_embed(bot: "WaniKaniBot", snap, pred, v):
    embed = discord.Embed(
        title=f"お疲れさま - jak minął dzień? - {bot.assistant_name}",
        description=random_quote(),
        color=0x6366F1,
    )
    embed.add_field(name="Recenzje teraz", value=str(snap.reviews_available), inline=True)
    embed.add_field(name="Lekcje teraz", value=str(snap.lessons_available), inline=True)
    embed.add_field(name="Apprentice", value=str(snap.apprentice_count), inline=True)
    embed.add_field(name="ETA poziomu", value=pred.human_eta(), inline=True)
    if v:
        embed.add_field(name="Streak", value=f"{v.streak_days} dni", inline=True)
        embed.add_field(
            name="Tempo",
            value="Idzie dobrze" if v.on_track else "Można szybciej",
            inline=True,
        )
    if snap.reviews_available > 50:
        embed.add_field(
            name="Uwaga",
            value=f"Masz **{snap.reviews_available}** recenzji w kolejce. "
                  "Krótka sesja jeszcze dzisiaj zaprocentuje jutro!",
            inline=False,
        )
    embed.set_footer(text=bot.signature)
    return embed


def _status_embed(bot: "WaniKaniBot", snap, pred, v):
    embed = discord.Embed(
        title=f"Status WaniKani - poziom {snap.level}",
        color=0xEC4899,
    )
    embed.add_field(name="Recenzje", value=str(snap.reviews_available), inline=True)
    embed.add_field(name="Lekcje", value=str(snap.lessons_available), inline=True)
    embed.add_field(name="ETA", value=pred.human_eta(), inline=True)
    embed.add_field(name="SRS", value=_format_srs(snap), inline=False)
    embed.add_field(
        name="Kanji poziomu",
        value=f"{snap.level_kanji_passed}/{snap.level_kanji_total} przy Guru+ "
              f"(potrzeba {pred.threshold_count})",
        inline=False,
    )
    if v:
        embed.add_field(name="Streak", value=f"{v.streak_days} dni", inline=True)
        embed.add_field(
            name="Recenzje/dzień (avg)",
            value=str(v.avg_reviews_done_per_day),
            inline=True,
        )
    embed.set_footer(text=bot.signature)
    return embed


def _daily_plan_embed(bot: "WaniKaniBot", plan, pred):
    embed = discord.Embed(
        title=f"{bot.assistant_emoji} Plan na {plan.date}",
        description=plan.motivational_note,
        color=0xFB7185,
    )
    embed.add_field(name="Recenzje do oczyszczenia", value=str(plan.reviews_to_clear), inline=True)
    embed.add_field(name="Rekomendowane lekcje", value=str(plan.recommended_lessons), inline=True)
    embed.add_field(name="ETA", value=plan.eta_text, inline=True)
    if plan.actions:
        embed.add_field(
            name="Akcje",
            value="\n".join(f"- {a}" for a in plan.actions),
            inline=False,
        )
    embed.set_footer(text=f"~{plan.estimated_time_min} min  ·  {bot.signature}")
    return embed


def _weekly_plan_embed(bot: "WaniKaniBot", wp, pred):
    embed = discord.Embed(
        title=f"{bot.assistant_emoji} Plan tygodnia od {wp.start_date}",
        color=0x10B981,
    )
    embed.add_field(name="Cel recenzji/dzień", value=str(wp.daily_review_target), inline=True)
    embed.add_field(name="Cel lekcji/dzień", value=str(wp.daily_lesson_target), inline=True)
    embed.add_field(name="Kanji do Guru/tydz", value=str(wp.weekly_kanji_to_guru), inline=True)
    embed.add_field(name="ETA", value=wp.eta_text, inline=True)
    if wp.notes:
        embed.add_field(name="Uwagi", value="\n".join(f"- {n}" for n in wp.notes), inline=False)
    embed.set_footer(text=bot.signature)
    return embed


def build_bot() -> WaniKaniBot:
    cfg = load_config()
    if not cfg.wanikani_token:
        raise RuntimeError("Brakuje WANIKANI_API_TOKEN w .env")
    discord_token = os.getenv("DISCORD_BOT_TOKEN", "").strip()
    if not discord_token:
        raise RuntimeError("Brakuje DISCORD_BOT_TOKEN w .env")
    owner_id_raw = os.getenv("DISCORD_USER_ID", "").strip()
    if not owner_id_raw:
        raise RuntimeError("Brakuje DISCORD_USER_ID w .env")
    try:
        owner_id = int(owner_id_raw)
    except ValueError as exc:
        raise RuntimeError("DISCORD_USER_ID musi być liczbą") from exc

    guild_id_raw = os.getenv("DISCORD_GUILD_ID", "").strip()
    guild_id = int(guild_id_raw) if guild_id_raw else None
    morning = int(os.getenv("DAILY_MORNING_HOUR_UTC", "8"))
    evening = int(os.getenv("DAILY_EVENING_HOUR_UTC", "20"))

    wk = WaniKaniClient(token=cfg.wanikani_token)
    store = ProgressStore(CACHE_DIR / "progress.db")

    bot = WaniKaniBot(
        wk=wk,
        store=store,
        owner_user_id=owner_id,
        guild_id=guild_id,
        assistant_name=cfg.assistant_name,
        assistant_title=cfg.assistant_title,
        assistant_emoji=cfg.assistant_emoji,
        morning_hour=morning,
        evening_hour=evening,
    )

    bot.morning_ping.change_interval(time=time(hour=morning, tzinfo=timezone.utc))
    bot.evening_ping.change_interval(time=time(hour=evening, tzinfo=timezone.utc))

    return bot


def run_bot() -> None:
    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s [%(levelname)s] %(name)s - %(message)s",
        datefmt="%Y-%m-%d %H:%M:%S",
    )
    bot = build_bot()
    bot.run(os.getenv("DISCORD_BOT_TOKEN", "").strip())

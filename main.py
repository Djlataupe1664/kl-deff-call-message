import os
import json
import base64
import asyncio
import threading
from datetime import datetime

import requests
import discord
from discord import app_commands
from discord.ext import commands
from flask import Flask, jsonify


# =========================================================
# CONFIGURATION
# =========================================================

DISCORD_TOKEN = os.getenv("DISCORD_TOKEN")
GUILD_ID = int(os.getenv("GUILD_ID", "1291147657892331604"))

GITHUB_TOKEN = os.getenv("GITHUB_TOKEN")
GITHUB_REPOSITORY = os.getenv("GITHUB_REPOSITORY")
GITHUB_FILE_PATH = "data/def_calls.json"

if not DISCORD_TOKEN:
    raise RuntimeError("DISCORD_TOKEN is missing.")
if not GITHUB_TOKEN or not GITHUB_REPOSITORY:
    raise RuntimeError("GITHUB_TOKEN and GITHUB_REPOSITORY must be configured.")

GITHUB_API_URL = (
    f"https://api.github.com/repos/{GITHUB_REPOSITORY}/contents/{GITHUB_FILE_PATH}"
)

github_headers = {
    "Accept": "application/vnd.github+json",
    "Authorization": f"Bearer {GITHUB_TOKEN}",
    "X-GitHub-Api-Version": "2022-11-28",
}

storage_lock = threading.Lock()


# =========================================================
# GITHUB STORAGE
# =========================================================

def load_storage():
    response = requests.get(
        GITHUB_API_URL,
        headers=github_headers,
        timeout=20,
    )

    if response.status_code == 404:
        return {}

    response.raise_for_status()
    file_data = response.json()
    decoded = base64.b64decode(file_data["content"]).decode("utf-8")
    return json.loads(decoded)


def save_storage(data):
    with storage_lock:
        # Retrieve the current SHA, required to update an existing file.
        response = requests.get(
            GITHUB_API_URL,
            headers=github_headers,
            timeout=20,
        )

        sha = None
        if response.status_code == 200:
            sha = response.json()["sha"]
        elif response.status_code != 404:
            response.raise_for_status()

        content = json.dumps(
            data,
            ensure_ascii=False,
            indent=2,
        )
        encoded_content = base64.b64encode(
            content.encode("utf-8")
        ).decode("ascii")

        payload = {
            "message": "Update KL DEF CALL contributions",
            "content": encoded_content,
        }

        if sha:
            payload["sha"] = sha

        update = requests.put(
            GITHUB_API_URL,
            headers=github_headers,
            json=payload,
            timeout=20,
        )
        update.raise_for_status()


def call_key(guild_id, channel_id, message_id):
    return f"{guild_id}:{channel_id}:{message_id}"


# =========================================================
# EMBED DISPLAY
# =========================================================

def format_number(number):
    return f"{number:,}".replace(",", " ")


def progress_text(kind, call):
    requested = call["requested"][kind]
    contributions = call["contributions"][kind]

    total = sum(contributions.values())

    percentage = round(total / requested * 100) if requested > 0 else 0
    percentage_display = min(percentage, 100)

    # Progress bar made with Discord-compatible characters
    filled = round(percentage_display / 10)
    empty = 10 - filled
    bar = "🟩" * filled + "⬜" * empty

    if kind == "crops":
        unit = " per hour"
    elif kind == "spy":
        unit = " spies"
    else:
        unit = " troops"

    lines = [
        f"**{percentage}%**",
        bar,
        f"{format_number(total)} / {format_number(requested)}{unit}",
        "",
        "**Contributions:**",
    ]

    if contributions:
        for user_id, amount in list(contributions.items())[:12]:
            lines.append(
                f"<@{user_id}> — {format_number(amount)}"
                f"{'/h' if kind == 'crops' else ''}"
            )
    else:
        lines.append("*No contributions yet*")

    return "\n".join(lines)



def build_embed(call):
    embed = discord.Embed(
        title="🛡️ KL DEFENCE CALL",
        description="⚠️ **REINFORCEMENTS NEEDED**",
        color=discord.Color.red(),
    )

    village_url = (
        "https://ts7.x1.international.travian.com/position_details.php"
        f"?x={call['x']}&y={call['y']}"
    )

    embed.add_field(
        name="🎯 TARGET VILLAGE",
        value=f"[({call['x']} | {call['y']})]({village_url})",
        inline=False,
    )

    embed.add_field(
        name="⏰ ARRIVAL",
        value=f"{call['date']} at {call['time']}",
        inline=False,
    )

    embed.add_field(
        name="⚔️ DEFENCE REQUESTED",
        value=format_number(call["requested"]["def"]),
        inline=True,
    )

    embed.add_field(
        name="🕵️ SPY REQUESTED",
        value=format_number(call["requested"]["spy"]),
        inline=True,
    )

    crops_requested = call["requested"]["crops"]
    crops_text = (
        f"{format_number(crops_requested)}/h"
        if crops_requested > 0
        else "NOT REQUIRED"
    )

    embed.add_field(
        name="🌾 CROPS REQUESTED",
        value=crops_text,
        inline=True,
    )

    embed.add_field(
        name="🧱 WALL LEVEL",
        value=f"{call['wall']}/20",
        inline=True,
    )

    embed.add_field(
        name="⚔️ DEF SENT",
        value=progress_text("def", call),
        inline=False,
    )

    embed.add_field(
        name="🕵️ SPY SENT",
        value=progress_text("spy", call),
        inline=False,
    )

    embed.add_field(
        name="🌾 CROPS SENT",
        value=(
            progress_text("crops", call)
            if crops_requested > 0
            else "Not required"
        ),
        inline=False,
    )

    embed.set_footer(
        text="Click a button and enter the amount you have actually sent."
    )

    return embed



# =========================================================
# CONTRIBUTION MODAL
# =========================================================

class ContributionModal(discord.ui.Modal):

    def __init__(self, kind, message_id, existing_amount=0):
        self.kind = kind
        self.message_id = message_id

        labels = {
            "def": "DEF troops sent",
            "spy": "Spies sent",
            "crops": "Crops sent per hour",
        }

        placeholders = {
            "def": "Example: 25000",
            "spy": "Example: 500",
            "crops": "Example: 50000",
        }

        super().__init__(
            title=labels[kind],
            custom_id=f"kl_contribution_{kind}_{message_id}",
        )

        self.amount = discord.ui.TextInput(
            label=labels[kind],
            placeholder=placeholders[kind],
            default=str(existing_amount) if existing_amount else None,
            required=True,
            max_length=15,
        )

        self.add_item(self.amount)

    async def on_submit(self, interaction: discord.Interaction):
        raw_value = str(self.amount.value).strip()

        # Accept numbers with spaces or commas as separators.
        cleaned = raw_value.replace(" ", "").replace(",", "")

        if not cleaned.isdigit():
            await interaction.response.send_message(
                "Please enter a valid positive number. Use 0 to remove your contribution.",
                ephemeral=True,
            )
            return

        amount = int(cleaned)

        key = call_key(
            interaction.guild_id,
            interaction.channel_id,
            self.message_id,
        )

        try:
            data = await asyncio.to_thread(load_storage)
            call = data.get("calls", {}).get(key)

            if not call:
                await interaction.response.send_message(
                    "This DEF CALL could not be found in storage. Please create a new call.",
                    ephemeral=True,
                )
                return

            if self.kind == "crops" and call["requested"]["crops"] == 0:
                await interaction.response.send_message(
                    "Crops are not required for this call.",
                    ephemeral=True,
                )
                return

            contributions = call["contributions"][self.kind]
            user_id = str(interaction.user.id)

            if amount == 0:
                contributions.pop(user_id, None)
            else:
                contributions[user_id] = amount

            await asyncio.to_thread(save_storage, data)

            channel = interaction.channel
            message = await channel.fetch_message(self.message_id)

            await message.edit(
                embed=build_embed(call),
                view=ContributionView(),
            )

            if amount == 0:
                confirmation = "Your contribution has been removed."
            else:
                confirmation = (
                    f"Your contribution has been updated: "
                    f"**{format_number(amount)}"
                    f"{'/h' if self.kind == 'crops' else ''}**."
                )

            await interaction.response.send_message(
                confirmation,
                ephemeral=True,
            )

        except Exception as error:
            print(f"Contribution error: {error}")
            if not interaction.response.is_done():
                await interaction.response.send_message(
                    "An error occurred while saving your contribution. Please try again.",
                    ephemeral=True,
                )


# =========================================================
# BUTTONS
# =========================================================

class ContributionView(discord.ui.View):

    def __init__(self):
        super().__init__(timeout=None)

    async def open_modal(self, interaction, kind):
        key = call_key(
            interaction.guild_id,
            interaction.channel_id,
            interaction.message.id,
        )

        try:
            data = await asyncio.to_thread(load_storage)
            call = data.get("calls", {}).get(key)

            if not call:
                await interaction.response.send_message(
                    "This is an older call or its data is unavailable. Please create a new /deff call.",
                    ephemeral=True,
                )
                return

            if kind == "crops" and call["requested"]["crops"] == 0:
                await interaction.response.send_message(
                    "Crops are not required for this call.",
                    ephemeral=True,
                )
                return

            existing = call["contributions"][kind].get(
                str(interaction.user.id),
                0,
            )

            await interaction.response.send_modal(
                ContributionModal(
                    kind,
                    interaction.message.id,
                    existing,
                )
            )

        except Exception as error:
            print(f"Button error: {error}")
            await interaction.response.send_message(
                "Unable to open the contribution form. Please try again.",
                ephemeral=True,
            )

    @discord.ui.button(
        label="DEF SENT",
        style=discord.ButtonStyle.success,
        emoji="⚔️",
        custom_id="kl_def_sent",
    )
    async def def_button(self, interaction, button):
        await self.open_modal(interaction, "def")

    @discord.ui.button(
        label="SPY SENT",
        style=discord.ButtonStyle.primary,
        emoji="🕵️",
        custom_id="kl_spy_sent",
    )
    async def spy_button(self, interaction, button):
        await self.open_modal(interaction, "spy")

    @discord.ui.button(
        label="CROPS SENT",
        style=discord.ButtonStyle.secondary,
        emoji="🌾",
        custom_id="kl_crops_sent",
    )
    async def crops_button(self, interaction, button):
        await self.open_modal(interaction, "crops")


# =========================================================
# DISCORD BOT
# =========================================================

intents = discord.Intents.default()


class KLDefCallBot(commands.Bot):

    async def setup_hook(self):
        self.add_view(ContributionView())

        guild = discord.Object(id=GUILD_ID)
        self.tree.copy_global_to(guild=guild)
        await self.tree.sync(guild=guild)

        print("KL DEF CALL BOT commands synchronized.")


bot = KLDefCallBot(
    command_prefix="!",
    intents=intents,
)


# =========================================================
# DATE AND TIME VALIDATION
# =========================================================


def validate_date_time(date_value, time_value):
    import re

    # DATE FORMATS
    parsed_date = None

    date_formats = [
        "%d/%m/%Y",
        "%d-%m-%Y",
        "%d.%m.%Y",
        "%Y-%m-%d",
        "%d/%m/%y",
        "%d-%m-%y",
    ]

    for date_format in date_formats:
        try:
            parsed_date = datetime.strptime(
                date_value.strip(),
                date_format,
            )
            break
        except ValueError:
            continue

    if parsed_date is None:
        raise ValueError(
            "Invalid date. Use DD/MM/YYYY, DD-MM-YYYY or YYYY-MM-DD."
        )

    # TIME FORMATS
    clean_time = time_value.strip().lower()

    # Remove spaces and normalize separators.
    clean_time = clean_time.replace(" ", "")
    clean_time = clean_time.replace("h", ":")
    clean_time = clean_time.replace(".", ":")

    # Accept 2030 as 20:30 and 8 as 08:00.
    if re.fullmatch(r"\d{3,4}", clean_time):
        clean_time = clean_time[:-2] + ":" + clean_time[-2:]

    elif re.fullmatch(r"\d{1,2}", clean_time):
        clean_time = clean_time + ":00"

    # Accept 8:5 as 08:05.
    match = re.fullmatch(r"(\d{1,2}):(\d{1,2})", clean_time)

    if not match:
        raise ValueError(
            "Invalid time. Examples: 20:30, 20h30, 2030, 20, 8:00 or 08.30."
        )

    hours = int(match.group(1))
    minutes = int(match.group(2))

    if not (0 <= hours <= 23 and 0 <= minutes <= 59):
        raise ValueError(
            "Invalid time. Hours must be 0-23 and minutes 0-59."
        )

    return (
        parsed_date.strftime("%d/%m/%Y"),
        f"{hours:02d}:{minutes:02d}",
    )


# =========================================================
# /DEFF COMMAND
# =========================================================

@bot.tree.command(
    name="deff",
    description="Create a KL defence call",
)
@app_commands.describe(
    x="Target village X coordinate",
    y="Target village Y coordinate",
    date="Arrival date, e.g. 05/12/2026",
    heure="Arrival time, e.g. 20:30",
    deff="Total defence troops requested",
    spy="Total spies requested",
    crops="Crops requested per hour (0 if not required)",
    mur="Wall level from 0 to 20",
)
async def deff(
    interaction: discord.Interaction,
    x: int,
    y: int,
    date: str,
    heure: str,
    deff: int,
    spy: int,
    crops: int,
    mur: int,
):
    if interaction.guild_id != GUILD_ID:
        await interaction.response.send_message(
            "This command is only available on the KL server.",
            ephemeral=True,
        )
        return

    if not (-200 <= x <= 200 and -200 <= y <= 200):
        await interaction.response.send_message(
            "Coordinates must be between -200 and 200.",
            ephemeral=True,
        )
        return

    if min(deff, spy, crops) < 0:
        await interaction.response.send_message(
            "Requested quantities cannot be negative.",
            ephemeral=True,
        )
        return

    if not 0 <= mur <= 20:
        await interaction.response.send_message(
            "Wall level must be between 0 and 20.",
            ephemeral=True,
        )
        return

    try:
        clean_date, clean_time = validate_date_time(date, heure)
    except ValueError as error:
        await interaction.response.send_message(
            str(error),
            ephemeral=True,
        )
        return

    call = {
        "guild_id": interaction.guild_id,
        "channel_id": interaction.channel_id,
        "x": x,
        "y": y,
        "date": clean_date,
        "time": clean_time,
        "wall": mur,
        "requested": {
            "def": deff,
            "spy": spy,
            "crops": crops,
        },
        "contributions": {
            "def": {},
            "spy": {},
            "crops": {},
        },
    }

async def deff(
    interaction: discord.Interaction,
    x: int,
    y: int,
    date: str,
    heure: str,
    deff: int,
    spy: int,
    crops: int,
    mur: int,
):
    # ... validations et création de call ...

    await interaction.response.send_message(
        content="@here",
        embed=build_embed(call),
        view=ContributionView(),
        allowed_mentions=discord.AllowedMentions(
            everyone=True,
            users=False,
            roles=False,
        ),
    )

    message = await interaction.original_response()
    call["message_id"] = message.id

    key = call_key(
        interaction.guild_id,
        interaction.channel_id,
        message.id,
    )

    try:
        data = await asyncio.to_thread(load_storage)
        data.setdefault("calls", {})[key] = call
        await asyncio.to_thread(save_storage, data)
    except Exception as error:
        print(f"Could not save new DEF CALL: {error}")
        await message.edit(
            content=(
                "@here\n⚠️ **WARNING: this call could not be saved to GitHub. "
                "Contribution tracking may not work until storage is fixed.**"
            ),
        )
    try:
        data = await asyncio.to_thread(load_storage)
        data.setdefault("calls", {})[key] = call
        await asyncio.to_thread(save_storage, data)
    except Exception as error:
        print(f"Could not save new DEF CALL: {error}")
        await message.edit(
            content=(
                "@here\n⚠️ **WARNING: this call could not be saved to GitHub. "
                "Contribution tracking may not work until storage is fixed.**"
            ),
        )


    try:
        data = await asyncio.to_thread(load_storage)
        data.setdefault("calls", {})[key] = call
        await asyncio.to_thread(save_storage, data)
    except Exception as error:
        print(f"Could not save new DEF CALL: {error}")
        await message.edit(
            content=(
                "⚠️ **WARNING: this call could not be saved to GitHub. "
                "Contribution tracking may not work until storage is fixed.**"
            ),
        )


# =========================================================
# FLASK SERVER FOR RENDER
# =========================================================

app = Flask(__name__)


@app.route("/")
def home():
    return jsonify({
        "status": "online",
        "bot": "KL DEF CALL BOT",
    })


@app.route("/health")
def health():
    return jsonify({
        "status": "ok",
        "bot": "KL DEF CALL BOT",
    })


# =========================================================
# START
# =========================================================

if __name__ == "__main__":
    from threading import Thread

    def run_flask():
        port = int(os.environ.get("PORT", 10000))
        app.run(host="0.0.0.0", port=port)

    Thread(target=run_flask, daemon=True).start()
    bot.run(DISCORD_TOKEN)

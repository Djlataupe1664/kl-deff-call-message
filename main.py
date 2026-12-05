
import os
import threading
from datetime import datetime

import discord
from discord import app_commands
from discord.ext import commands
from flask import Flask, jsonify

# =========================
# CONFIGURATION
# =========================

TOKEN = os.getenv("DISCORD_TOKEN")
GUILD_ID = os.getenv("GUILD_ID")

if not TOKEN:
    raise RuntimeError("DISCORD_TOKEN is missing")

# =========================
# WEB SERVER - RENDER
# =========================

app = Flask(__name__)

@app.route("/")
def home():
    return jsonify({
        "status": "online",
        "bot": "KL DEF CALL BOT"
    })

@app.route("/health")
def health():
    return jsonify({
        "status": "ok",
        "bot": "KL DEF CALL BOT"
    })

def start_web():
    port = int(os.getenv("PORT", 10000))
    app.run(host="0.0.0.0", port=port)

# =========================
# DISCORD BOT
# =========================

intents = discord.Intents.default()

class ConfirmationView(discord.ui.View):

    def __init__(self):
        super().__init__(timeout=None)

    async def confirm(self, interaction, field_name):
        embed = interaction.message.embeds[0]
        user = interaction.user.mention

        field_index = next(
            (i for i, f in enumerate(embed.fields)
             if f.name == field_name),
            None
        )

        if field_index is None:
            await interaction.response.send_message(
                "Confirmation unavailable.",
                ephemeral=True
            )
            return

        field = embed.fields[field_index]
        users = [] if field.value == "—" else field.value.split("\n")

        if user in users:
            users.remove(user)
            message = "Your confirmation has been cancelled."
        else:
            users.append(user)
            message = "Your confirmation has been registered!"

        new_value = "\n".join(users) if users else "—"

        embed.set_field_at(
            field_index,
            name=field.name,
            value=new_value,
            inline=True
        )

        await interaction.response.edit_message(embed=embed)
        await interaction.followup.send(message, ephemeral=True)

    @discord.ui.button(
        label="DEF SENT",
        style=discord.ButtonStyle.success,
        custom_id="kl_def_sent"
    )
    async def def_sent(self, interaction, button):
        await self.confirm(interaction, "🛡️ DEF SENT")

    @discord.ui.button(
        label="SPY SENT",
        style=discord.ButtonStyle.primary,
        custom_id="kl_spy_sent"
    )
    async def spy_sent(self, interaction, button):
        await self.confirm(interaction, "👁️ SPY SENT")

    @discord.ui.button(
        label="CROPS SENT",
        style=discord.ButtonStyle.secondary,
        custom_id="kl_crops_sent"
    )
    async def crops_sent(self, interaction, button):
        await self.confirm(interaction, "🌾 CROPS SENT")


class KLDefCallBot(commands.Bot):

    async def setup_hook(self):
        # Restore persistent buttons after restart
        self.add_view(ConfirmationView())

        if GUILD_ID:
            guild = discord.Object(id=int(GUILD_ID))
            self.tree.copy_global_to(guild=guild)
            await self.tree.sync(guild=guild)
            print("KL commands synchronized to guild.")
        else:
            await self.tree.sync()
            print("Global commands synchronized.")

bot = KLDefCallBot(
    command_prefix="!",
    intents=intents
)

# =========================
# DEF CALL COMMAND
# =========================

@bot.tree.command(
    name="deff",
    description="Create a KL defence call"
)
@app_commands.describe(
    x="Village X coordinate",
    y="Village Y coordinate",
    date="Arrival date (DD/MM/YYYY)",
    heure="Arrival time (HH:MM)",
    deff="Total defence troops required",
    spy="Total scouts/spies required",
    crops="Crops required per hour (0 if none)",
    mur="Wall level (0 to 20)"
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
    mur: app_commands.Range[int, 0, 20]
):

    
    # Validate date and time
    date_clean = date.strip()
    heure_clean = heure.strip().lower().replace("h", ":")

    arrival = None

    for date_format in (
        "%d/%m/%Y",
        "%d-%m-%Y",
        "%d.%m.%Y",
        "%Y-%m-%d"
    ):
        try:
            parsed_date = datetime.strptime(date_clean, date_format)
            parsed_time = datetime.strptime(heure_clean, "%H:%M")

            arrival = datetime.combine(
                parsed_date.date(),
                parsed_time.time()
            )
            break
        except ValueError:
            continue

    if arrival is None:
        await interaction.response.send_message(
            "Invalid date or time. Examples: "
            "05/12/2026, 5-12-2026 or 2026-12-05. "
            "Time: 20:30 or 20h30.",
            ephemeral=True
        )
        return

    if not (-200 <= x <= 200 and -200 <= y <= 200):
        await interaction.response.send_message(
            "Coordinates must be between -200 and 200.",
            ephemeral=True
        )
        return

    if deff < 0 or spy < 0 or crops < 0:
        await interaction.response.send_message(
            "Numbers cannot be negative.",
            ephemeral=True
        )
        return

    embed = discord.Embed(
        title="🛡️ KL DEFENCE CALL",
        description=(
            "⚠️ **REINFORCEMENTS NEEDED**\n\n"
            f"**TARGET VILLAGE:** ({x} | {y})\n"
            f"**ARRIVAL:** {arrival.strftime('%d/%m/%Y - %H:%M')}"
        ),
        color=discord.Color.red(),
        timestamp=datetime.now()
    )

    embed.add_field(
        name="🛡️ DEFENCE TROOPS",
        value=f"**{deff:,}**",
        inline=True
    )

    embed.add_field(
        name="👁️ SCOUTS / SPIES",
        value=f"**{spy:,}**",
        inline=True
    )

    embed.add_field(
        name="🌾 CROPS / HOUR",
        value=f"**{crops:,}**" if crops else "**NOT REQUIRED**",
        inline=True
    )

    embed.add_field(
        name="🏰 WALL LEVEL",
        value=f"**{mur}/20**",
        inline=True
    )

    embed.add_field(
        name="🛡️ DEF SENT",
        value="—",
        inline=True
    )

    embed.add_field(
        name="👁️ SPY SENT",
        value="—",
        inline=True
    )

    embed.add_field(
        name="🌾 CROPS SENT",
        value="—",
        inline=True
    )

    embed.add_field(
        name="ALL KL MEMBERS",
        value=(
            "Please send your defensive troops and scouts "
            "before the arrival time.\n"
            "Confirm your support using the buttons below."
        ),
        inline=False
    )

    embed.set_footer(text="KNIGHTS LEGION | KL DEFENCE DEPARTMENT")

    await interaction.response.send_message(
        embed=embed,
        view=ConfirmationView()
    )

# =========================
# START
# =========================

if __name__ == "__main__":
    threading.Thread(
        target=start_web,
        daemon=True
    ).start()

    bot.run(TOKEN)


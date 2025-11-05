import discord
from discord.ext import commands
from discord import app_commands, Interaction, ui
import json, os, asyncio

# =============================
# CONFIGURATION
# =============================
CONFIG = {
    "chef_role": "Chef",
    "customer_role": "Customer",
    "channels": {
        "order_here": "order-here",
        "open_close": "open-close",
        "vouches": "vouches",
        "canada_tickets": "canada tickets",
        "us_tickets": "US tickets"
    }
}

orders_file = "orders.json"
store_file = "store.json"

# =============================
# UTILS
# =============================
def load_json(filename, default):
    if not os.path.exists(filename):
        with open(filename, 'w') as f:
            json.dump(default, f, indent=4)
    with open(filename, 'r') as f:
        return json.load(f)

def save_json(filename, data):
    with open(filename, 'w') as f:
        json.dump(data, f, indent=4)

orders = load_json(orders_file, {})
store = load_json(store_file, {"open": False})

def make_embed(title, description=None, color=discord.Color.blurple()):
    return discord.Embed(title=title, description=description, color=color)

# =============================
# BOT SETUP
# =============================
intents = discord.Intents.default()
intents.message_content = True
intents.members = True
bot = commands.Bot(command_prefix="!", intents=intents, help_command=None)

TOKEN = os.getenv("DISCORD_TOKEN")  # Put your token in .env

# =============================
# AUTOMATIC CUSTOMER ROLE ASSIGN
# =============================
@bot.event
async def on_member_join(member):
    role = discord.utils.get(member.guild.roles, name=CONFIG["customer_role"])
    if role:
        await member.add_roles(role)

# =============================
# STORE OPEN/CLOSE WITH CHANNEL NAME
# =============================
async def update_open_close_channel(guild):
    channel_name = CONFIG["channels"]["open_close"]
    channel = discord.utils.get(guild.text_channels, name=channel_name)
    if channel:
        if store["open"]:
            await channel.edit(name=f"🟢 Open")
        else:
            await channel.edit(name=f"🔴 Closed")

@bot.command()
@commands.has_role(CONFIG["chef_role"])
async def openshop(ctx):
    store["open"] = True
    save_json(store_file, store)
    await update_open_close_channel(ctx.guild)
    await ctx.send("🟢 Store is now OPEN!")

@bot.command()
@commands.has_role(CONFIG["chef_role"])
async def closeshop(ctx):
    store["open"] = False
    save_json(store_file, store)
    await update_open_close_channel(ctx.guild)
    await ctx.send("🔴 Store is now CLOSED!")

# =============================
# ORDER PANEL BUTTONS
# =============================
class OrderButtons(discord.ui.View):
    def __init__(self):
        super().__init__(timeout=None)

    @discord.ui.button(label="$25 Off", style=discord.ButtonStyle.green)
    async def off25(self, interaction: Interaction, button: discord.ui.Button):
        await start_order(interaction, "25OFF")

    @discord.ui.button(label="$20 Off", style=discord.ButtonStyle.green)
    async def off20(self, interaction: Interaction, button: discord.ui.Button):
        await start_order(interaction, "20OFF")

    @discord.ui.button(label="$20 Off Canada (CA)", style=discord.ButtonStyle.green)
    async def off20ca(self, interaction: Interaction, button: discord.ui.Button):
        await start_order(interaction, "20OFF_CA")

    @discord.ui.button(label="$30 Off Canada (CA) Pickup", style=discord.ButtonStyle.green)
    async def off30ca(self, interaction: Interaction, button: discord.ui.Button):
        await start_order(interaction, "30OFF_CA_PICKUP")

async def start_order(interaction: Interaction, discount_type: str):
    if not store["open"]:
        await interaction.response.send_message("🔴 The store is currently closed!", ephemeral=True)
        return
    modal = OrderModal(discount_type)
    await interaction.response.send_modal(modal)

# =============================
# ORDER MODAL FORM
# =============================
class OrderModal(ui.Modal, title="🍔 Place Your Order"):
    def __init__(self, discount_type):
        super().__init__()
        self.discount_type = discount_type
        self.add_item(ui.TextInput(label="Your Name", placeholder="John Doe"))
        self.add_item(ui.TextInput(label="Your Uber Eats Link", placeholder="Paste your link"))
        self.add_item(ui.TextInput(label="Country (CA or US)", placeholder="CA or US", max_length=2))
        self.add_item(ui.TextInput(label="Any Special Instructions", style=discord.TextStyle.paragraph, required=False))

    async def on_submit(self, interaction: Interaction):
        user = interaction.user
        name = self.children[0].value
        link = self.children[1].value
        country = self.children[2].value.upper()
        notes = self.children[3].value

        category_name = CONFIG["channels"]["canada_tickets"] if country=="CA" else CONFIG["channels"]["us_tickets"]
        category = discord.utils.get(interaction.guild.categories, name=category_name)
        if not category:
            await interaction.response.send_message(f"❌ Category '{category_name}' not found.", ephemeral=True)
            return

        ticket_channel = await interaction.guild.create_text_channel(
            name=f"{user.name}-order",
            category=category,
            topic=f"Order for {user.name} | Discount: {self.discount_type}"
        )

        orders[str(ticket_channel.id)] = {
            "user": user.id,
            "discount": self.discount_type,
            "name": name,
            "link": link,
            "country": country,
            "notes": notes,
            "status": "Received"
        }
        save_json(orders_file, orders)

        await ticket_channel.set_permissions(user, read_messages=True, send_messages=True)
        await ticket_channel.set_permissions(interaction.guild.default_role, read_messages=False)

        embed = make_embed("🧾 New Order Received!", f"**Name:** {name}\n**Discount:** {self.discount_type}\n**Uber Link:** {link}\n**Country:** {country}\n**Notes:** {notes}")
        view = ChefControl(ticket_channel.id, user.id)
        await ticket_channel.send(f"{user.mention} | <@&{discord.utils.get(interaction.guild.roles, name=CONFIG['chef_role']).id}>", embed=embed, view=view)
        await interaction.response.send_message(f"✅ Ticket created: {ticket_channel.mention}", ephemeral=True)

# =============================
# CHEF CONTROL BUTTONS
# =============================
class ChefControl(discord.ui.View):
    def __init__(self, ticket_id, user_id):
        super().__init__(timeout=None)
        self.ticket_id = ticket_id
        self.user_id = user_id

    async def update_status(self, interaction: Interaction, status: str):
        if CONFIG["chef_role"] not in [r.name for r in interaction.user.roles]:
            await interaction.response.send_message("❌ Only Chefs can change status.", ephemeral=True)
            return
        orders[str(self.ticket_id)]["status"] = status
        save_json(orders_file, orders)
        # Edit channel topic so user can see status
        channel = interaction.guild.get_channel(self.ticket_id)
        await channel.edit(topic=f"Status: {status}")
        await interaction.response.send_message(f"✅ Status updated to **{status}**", ephemeral=True)

    @discord.ui.button(label="Prepare", style=discord.ButtonStyle.primary)
    async def prepare(self, interaction: Interaction, button: discord.ui.Button):
        await self.update_status(interaction, "Preparing")

    @discord.ui.button(label="Out for Delivery", style=discord.ButtonStyle.blurple)
    async def out_for_delivery(self, interaction: Interaction, button: discord.ui.Button):
        await self.update_status(interaction, "Out for Delivery")

    @discord.ui.button(label="Delivered", style=discord.ButtonStyle.green)
    async def delivered(self, interaction: Interaction, button: discord.ui.Button):
        await self.update_status(interaction, "Delivered")
        await prompt_vouch(interaction, self.ticket_id)

    @discord.ui.button(label="Close Ticket", style=discord.ButtonStyle.red)
    async def close(self, interaction: Interaction, button: discord.ui.Button):
        if CONFIG["chef_role"] not in [r.name for r in interaction.user.roles]:
            await interaction.response.send_message("❌ Only Chefs can close tickets.", ephemeral=True)
            return
        channel = interaction.guild.get_channel(self.ticket_id)
        await channel.send("🔒 Ticket closed by Chef.")
        await asyncio.sleep(3)
        await channel.delete()
        orders.pop(str(self.ticket_id), None)
        save_json(orders_file, orders)

# =============================
# VOUCH SYSTEM
# =============================
async def prompt_vouch(interaction: Interaction, ticket_id):
    user_id = orders[str(ticket_id)]["user"]
    user = await bot.fetch_user(user_id)
    try:
        await user.send("📸 Please send a photo and short vouch for your order!")
    except:
        await interaction.followup.send("❌ Couldn't DM the user for a vouch.", ephemeral=True)

@bot.event
async def on_message(message):
    if message.guild is None and message.attachments and message.content:
        embed = make_embed("🧾 New Customer Vouch", f"**User:** {message.author}\n**Message:** {message.content}")
        embed.set_image(url=message.attachments[0].url)
        for guild in bot.guilds

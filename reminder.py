import discord
from discord.ext import commands, tasks
from datetime import datetime, timedelta
import asyncio
import os
from dotenv import load_dotenv

# Load environment variables
load_dotenv()

class BreakReminderSystem(commands.Cog):
    def __init__(self, bot):
        self.bot = bot
        # Dictionary to store user sessions: {user_id: {'clock_in_time': datetime, 'last_reminder': datetime}}
        self.active_sessions = {}
        # Channel ID where break reminders will be sent (loaded from .env)
        self.break_reminder_channel_id = int(os.getenv('BREAK_REMINDER_CHANNEL_ID'))
        # Start the background task
        self.check_break_reminders.start()
    
    def cog_unload(self):
        """Clean up when cog is unloaded"""
        self.check_break_reminders.cancel()
    
    def set_reminder_channel(self, channel_id: int):
        """Set the channel where break reminders will be sent"""
        self.break_reminder_channel_id = channel_id
    
    def clock_in_user(self, user_id: int):
        """
        Call this function when a user clocks in.
        Integrate this with your existing clock-in code.
        """
        self.active_sessions[user_id] = {
            'clock_in_time': datetime.now(),
            'last_reminder': datetime.now()
        }
        print(f"User {user_id} clocked in at {datetime.now()}")
    
    def clock_out_user(self, user_id: int):
        """
        Call this function when a user clocks out.
        Integrate this with your existing clock-out code.
        """
        if user_id in self.active_sessions:
            del self.active_sessions[user_id]
            print(f"User {user_id} clocked out at {datetime.now()}")
    
    @tasks.loop(minutes=1)  # Check every minute
    async def check_break_reminders(self):
        """Background task that checks if any user needs a break reminder"""
        if not self.break_reminder_channel_id:
            return
        
        channel = self.bot.get_channel(self.break_reminder_channel_id)
        if not channel:
            print(f"Break reminder channel {self.break_reminder_channel_id} not found!")
            return
        
        current_time = datetime.now()
        
        # Check each active session
        for user_id, session_data in list(self.active_sessions.items()):
            last_reminder = session_data['last_reminder']
            time_since_reminder = current_time - last_reminder
            
            # If 60 minutes have passed since last reminder
            if time_since_reminder >= timedelta(minutes=60):
                # Get the user object
                user = await self.bot.fetch_user(user_id)
                
                # Calculate total time worked
                total_time_worked = current_time - session_data['clock_in_time']
                hours_worked = int(total_time_worked.total_seconds() // 3600)
                minutes_worked = int((total_time_worked.total_seconds() % 3600) // 60)
                
                # Send break reminder
                embed = discord.Embed(
                    title="⏰ Break Time Reminder!",
                    description=f"{user.mention}, you've been working for **{hours_worked}h {minutes_worked}m**.\n\n"
                                f"It's time to take a **10-minute break**! 🧘‍♂️\n\n"
                                f"Remember to:\n"
                                f"• Stretch your legs 🚶‍♂️\n"
                                f"• Rest your eyes 👀\n"
                                f"• Hydrate 💧\n"
                                f"• Take a mental break 🧠",
                    color=discord.Color.blue(),
                    timestamp=current_time
                )
                embed.set_footer(text="Take care of yourself! 💙")
                
                await channel.send(embed=embed)
                
                # Update last reminder time
                self.active_sessions[user_id]['last_reminder'] = current_time
                print(f"Break reminder sent to user {user_id}")
    
    @check_break_reminders.before_loop
    async def before_check_break_reminders(self):
        """Wait until the bot is ready before starting the loop"""
        await self.bot.wait_until_ready()
    
    # Example commands (integrate with your existing clock-in/out system)
    
    @commands.command(name='clockin')
    async def clockin_command(self, ctx):
        """Example clock-in command"""
        self.clock_in_user(ctx.author.id)
        await ctx.send(f"{ctx.author.mention} has clocked in! Break reminders will be sent every 60 minutes.")
    
    @commands.command(name='clockout')
    async def clockout_command(self, ctx):
        """Example clock-out command"""
        self.clock_out_user(ctx.author.id)
        await ctx.send(f"{ctx.author.mention} has clocked out! Break reminders stopped.")
    
    @commands.command(name='setbreakchannel')
    @commands.has_permissions(administrator=True)
    async def set_break_channel(self, ctx, channel: discord.TextChannel):
        """Set the channel for break reminders (Admin only)"""
        self.set_reminder_channel(channel.id)
        await ctx.send(f"Break reminders will now be sent to {channel.mention}")
    
    @commands.command(name='activesessions')
    @commands.has_permissions(administrator=True)
    async def active_sessions_command(self, ctx):
        """View all active clocked-in sessions (Admin only)"""
        if not self.active_sessions:
            await ctx.send("No active sessions currently.")
            return
        
        embed = discord.Embed(
            title="Active Clocked-In Sessions",
            color=discord.Color.green(),
            timestamp=datetime.now()
        )
        
        for user_id, session_data in self.active_sessions.items():
            user = await self.bot.fetch_user(user_id)
            clock_in_time = session_data['clock_in_time']
            time_worked = datetime.now() - clock_in_time
            hours = int(time_worked.total_seconds() // 3600)
            minutes = int((time_worked.total_seconds() % 3600) // 60)
            
            embed.add_field(
                name=f"{user.name}",
                value=f"Clocked in: {clock_in_time.strftime('%H:%M:%S')}\n"
                      f"Time worked: {hours}h {minutes}m",
                inline=False
            )
        
        await ctx.send(embed=embed)


# Setup function to add the cog to your bot
async def setup(bot):
    await bot.add_cog(BreakReminderSystem(bot))


# Example of how to use this in your main bot file:
"""
# In your main bot file:

import discord
from discord.ext import commands

# Create your bot
intents = discord.Intents.default()
intents.message_content = True
intents.members = True

bot = commands.Bot(command_prefix='!', intents=intents)

@bot.event
async def on_ready():
    print(f'{bot.user} has connected to Discord!')
    # Load the break reminder cog
    await bot.load_extension('break_reminder_system')
    
    # Set the break reminder channel ID
    break_cog = bot.get_cog('BreakReminderSystem')
    if break_cog:
        break_cog.set_reminder_channel(YOUR_CHANNEL_ID_HERE)

# Run the bot
bot.run('YOUR_BOT_TOKEN_HERE')
"""

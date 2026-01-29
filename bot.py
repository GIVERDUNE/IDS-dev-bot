import discord
from discord.ext import commands
from discord import app_commands
from discord.ext import tasks
import json
import os
from datetime import datetime, timedelta
from typing import Optional, Dict, List
import asyncio
from dotenv import load_dotenv
import matplotlib.pyplot as plt
import matplotlib.dates as mdates
from io import BytesIO

load_dotenv()

# Configuration from environment variables
TOKEN = os.getenv('DISCORD_BOT_TOKEN')
LOG_CHANNEL_ID = int(os.getenv('LOG_CHANNEL_ID', 1466069738433019995))
TASK_CHANNEL_ID = int(os.getenv('TASK_CHANNEL_ID', 1464755153839063080))
REQUIRED_ROLE = os.getenv('REQUIRED_ROLE')
MAX_WORK_HOURS = int(os.getenv('MAX_WORK_HOURS', 8))
REMINDER_INTERVAL = int(os.getenv('REMINDER_INTERVAL_MINUTES', 60))

# Data storage
DATA_FILE = 'bot_data.json'

from discord.ext import tasks
from datetime import datetime

class GameDevBot(commands.Bot):
    def __init__(self):
        intents = discord.Intents.default()
        intents.message_content = True
        intents.members = True
        super().__init__(command_prefix='!', intents=intents)
        self.clocked_in_users: Dict[int, dict] = {}
        self.user_tasks: Dict[int, List[dict]] = {}
        self.weekly_hours: Dict[int, float] = {}
        self.reminders: List[dict] = []
        self.session_history: List[dict] = []  # NEW: Store all clock-in/out sessions
        self.load_data()
        
    def load_data(self):
        """Load persistent data from JSON file"""
        try:
            if os.path.exists(DATA_FILE):
                with open(DATA_FILE, 'r') as f:
                    data = json.load(f)
                    self.user_tasks = {int(k): v for k, v in data.get('tasks', {}).items()}
                    self.weekly_hours = {int(k): v for k, v in data.get('weekly_hours', {}).items()}
                    self.session_history = data.get('session_history', [])  # NEW
        except Exception as e:
            print(f"Error loading data: {e}")
    
    def save_data(self):
        """Save persistent data to JSON file"""
        try:
            data = {
                'tasks': {str(k): v for k, v in self.user_tasks.items()},
                'weekly_hours': {str(k): v for k, v in self.weekly_hours.items()},
                'session_history': self.session_history  # NEW
            }
            with open(DATA_FILE, 'w') as f:
                json.dump(data, f, indent=2)
        except Exception as e:
            print(f"Error saving data: {e}")

    async def setup_hook(self):
        """Setup hook called when bot starts"""
        await self.tree.sync()

# Initialize bot
bot = GameDevBot()

# Helper Functions
def create_embed(title: str, description: str = "", color: discord.Color = discord.Color.blue()) -> discord.Embed:
    """Create a standardized embed"""
    embed = discord.Embed(title=title, description=description, color=color, timestamp=datetime.utcnow())
    return embed

def format_duration(seconds: int) -> str:
    """Format duration in seconds to readable string"""
    hours = seconds // 3600
    minutes = (seconds % 3600) // 60
    return f"{hours}h {minutes}m"

def get_pending_tasks(user_id: int) -> List[dict]:
    """Get pending tasks for a user"""
    if user_id not in bot.user_tasks:
        return []
    return [task for task in bot.user_tasks[user_id] if not task.get('completed', False)]

def get_completed_tasks(user_id: int) -> List[dict]:
    """Get completed tasks for a user"""
    if user_id not in bot.user_tasks:
        return []
    return [task for task in bot.user_tasks[user_id] if task.get('completed', False)]

def has_required_role(interaction: discord.Interaction) -> bool:
    """Check if user has the required role"""
    if not interaction.guild:
        return False
    member = interaction.guild.get_member(interaction.user.id)
    if not member:
        return False
    return any(role.name == REQUIRED_ROLE for role in member.roles)

async def send_to_log_channel(embed: discord.Embed):
    """Send embed to log channel"""
    if LOG_CHANNEL_ID:
        channel = bot.get_channel(LOG_CHANNEL_ID)
        if channel:
            await channel.send(embed=embed)

async def send_to_task_channel(embed: discord.Embed):
    """Send embed to task channel"""
    if TASK_CHANNEL_ID:
        channel = bot.get_channel(TASK_CHANNEL_ID)
        if channel:
            await channel.send(embed=embed)

# Background Tasks
@tasks.loop(hours=1)
async def hourly_reminder_task(bot_instance):
    """Send hourly reminders to clocked-in users"""
    current_time = datetime.utcnow()
    for user_id, data in bot_instance.clocked_in_users.items():
        duration = (current_time - data['time']).total_seconds()
        hours = int(duration / 3600)
        
        if hours > 0 and hours % 1 == 0:  # Every hour
            try:
                user = await bot_instance.fetch_user(user_id)
                embed = create_embed(
                    "⏰ Hourly Check-in",
                    f"You've been working for **{hours} hour(s)**. Don't forget to take breaks!",
                    discord.Color.blue()
                )
                await user.send(embed=embed)
            except:
                pass

@tasks.loop(hours=168)  # Once a week (168 hours)
async def weekly_report_task(bot_instance):
    """Send weekly report and reset weekly hours"""
    if LOG_CHANNEL_ID:
        channel = bot_instance.get_channel(LOG_CHANNEL_ID)
        if channel:
            report_lines = []
            total_hours = 0
            
            for user_id, hours in sorted(bot_instance.weekly_hours.items(), key=lambda x: x[1], reverse=True):
                try:
                    user = await bot_instance.fetch_user(user_id)
                    report_lines.append(f"{user.mention}: **{format_duration(int(hours * 3600))}**")
                    total_hours += hours
                except:
                    continue
            
            if report_lines:
                embed = create_embed(
                    "📊 Weekly Work Report",
                    "\n".join(report_lines) + f"\n\n**Total:** {format_duration(int(total_hours * 3600))}",
                    discord.Color.purple()
                )
                await channel.send(embed=embed)
    
    # Reset weekly hours
    bot_instance.weekly_hours.clear()
    bot_instance.save_data()

# Slash Commands

@bot.tree.command(name="clockin", description="Clock in to start your work session")
async def clock_in(interaction: discord.Interaction):
    """Clock in command"""
    if not has_required_role(interaction):
        embed = create_embed(
            "❌ Permission Denied",
            f"You need the **{REQUIRED_ROLE}** role to clock in.",
            discord.Color.red()
        )
        await interaction.response.send_message(embed=embed, ephemeral=True)
        return
    
    user_id = interaction.user.id
    
    if user_id in bot.clocked_in_users:
        embed = create_embed(
            "⚠️ Already Clocked In",
            "You are already clocked in!",
            discord.Color.orange()
        )
        await interaction.response.send_message(embed=embed, ephemeral=True)
        return
    
    # Clock in the user
    clock_in_time = datetime.utcnow()
    bot.clocked_in_users[user_id] = {
        'time': clock_in_time,
        'last_reminder': clock_in_time
    }
    
    # INTEGRATION: Also trigger the break reminder system
    break_cog = bot.get_cog('BreakReminderSystem')
    if break_cog:
        break_cog.clock_in_user(user_id)
    
    # Get current tasks
    pending_tasks = get_pending_tasks(user_id)
    task_list = "\n".join([f"{i+1}. {task['description']}" for i, task in enumerate(pending_tasks)])
    if not task_list:
        task_list = "No pending tasks"
    
    # Send to log channel
    log_embed = create_embed(
        "🟢 User Clocked In",
        f"**User:** {interaction.user.mention}\n**Time (UTC):** {clock_in_time.strftime('%Y-%m-%d %H:%M:%S')}\n\n**Current Tasks:**\n{task_list}",
        discord.Color.green()
    )
    await send_to_log_channel(log_embed)
    
    # Respond to user
    response_embed = create_embed(
        "✅ Clocked In Successfully",
        f"You clocked in at **{clock_in_time.strftime('%H:%M:%S UTC')}**\n\n**Your Current Tasks:**\n{task_list}",
        discord.Color.green()
    )
    await interaction.response.send_message(embed=response_embed, ephemeral=True)

@bot.tree.command(name="clockout", description="Clock out and mark completed tasks")
@app_commands.describe(completed_tasks="Comma-separated task numbers you completed (e.g., 1,3,5)")
async def clock_out(interaction: discord.Interaction, completed_tasks: str = ""):
    """Clock out command"""
    user_id = interaction.user.id
    
    if user_id not in bot.clocked_in_users:
        embed = create_embed(
            "⚠️ Not Clocked In",
            "You are not currently clocked in!",
            discord.Color.orange()
        )
        await interaction.response.send_message(embed=embed, ephemeral=True)
        return
    
    # Calculate session duration
    clock_in_time = bot.clocked_in_users[user_id]['time']
    clock_out_time = datetime.utcnow()
    duration = (clock_out_time - clock_in_time).total_seconds()
    hours_worked = duration / 3600
    
    # NEW: Save session to history
    bot.session_history.append({
        'user_id': user_id,
        'clock_in': clock_in_time.isoformat(),
        'clock_out': clock_out_time.isoformat(),
        'duration_seconds': int(duration)
    })
    
    # Update weekly hours
    if user_id not in bot.weekly_hours:
        bot.weekly_hours[user_id] = 0.0
    bot.weekly_hours[user_id] += hours_worked
    
    # INTEGRATION: Also trigger the break reminder system
    break_cog = bot.get_cog('BreakReminderSystem')
    if break_cog:
        break_cog.clock_out_user(user_id)
    
    # Process completed tasks
    completed_task_indices = []
    if completed_tasks.strip():
        try:
            completed_task_indices = [int(x.strip()) - 1 for x in completed_tasks.split(',')]
        except ValueError:
            pass
    
    pending_tasks = get_pending_tasks(user_id)
    completed_task_list = []
    remaining_task_list = []
    
    for idx, task in enumerate(pending_tasks):
        if idx in completed_task_indices:
            task['completed'] = True
            task['completed_at'] = clock_out_time.isoformat()
            completed_task_list.append(task['description'])
        else:
            remaining_task_list.append(task['description'])
    
    bot.save_data()
    
    # Remove from clocked in users
    del bot.clocked_in_users[user_id]
    
    # Send clock out log
    log_embed = create_embed(
        "🔴 User Clocked Out",
        f"**User:** {interaction.user.mention}\n**Clock In:** {clock_in_time.strftime('%H:%M:%S UTC')}\n**Clock Out:** {clock_out_time.strftime('%H:%M:%S UTC')}\n**Duration:** {format_duration(int(duration))}\n**Weekly Total:** {format_duration(int(bot.weekly_hours[user_id] * 3600))}",
        discord.Color.red()
    )
    await send_to_log_channel(log_embed)
    
    # Send completed tasks to task channel
    if completed_task_list:
        completed_embed = create_embed(
            "✅ Tasks Completed",
            f"**User:** {interaction.user.mention}\n\n" + "\n".join([f"✓ {task}" for task in completed_task_list]),
            discord.Color.green()
        )
        await send_to_task_channel(completed_embed)
    
    # Send pending tasks to task channel
    if remaining_task_list:
        pending_embed = create_embed(
            "📋 Pending Tasks",
            f"**User:** {interaction.user.mention}\n\n" + "\n".join([f"⏳ {task}" for task in remaining_task_list]),
            discord.Color.gold()
        )
        await send_to_task_channel(pending_embed)
    
    # Respond to user
    response_embed = create_embed(
        "✅ Clocked Out Successfully",
        f"**Session Duration:** {format_duration(int(duration))}\n**Weekly Total:** {format_duration(int(bot.weekly_hours[user_id] * 3600))}\n\n**Tasks Completed:** {len(completed_task_list)}\n**Tasks Remaining:** {len(remaining_task_list)}",
        discord.Color.blue()
    )
    await interaction.response.send_message(embed=response_embed, ephemeral=True)

@bot.tree.command(name="break", description="Take a break (pauses your work timer)")
@app_commands.describe(minutes="Break duration in minutes (default: 10)")
async def take_break(interaction: discord.Interaction, minutes: int = 10):
    """Take a break and pause the work timer"""
    user_id = interaction.user.id
    
    if user_id not in bot.clocked_in_users:
        embed = create_embed(
            "⚠️ Not Clocked In",
            "You need to be clocked in to take a break!",
            discord.Color.orange()
        )
        await interaction.response.send_message(embed=embed, ephemeral=True)
        return
    
    if minutes < 1 or minutes > 60:
        embed = create_embed(
            "❌ Invalid Duration",
            "Break duration must be between 1 and 60 minutes.",
            discord.Color.red()
        )
        await interaction.response.send_message(embed=embed, ephemeral=True)
        return
    
    # Store current session data
    current_session = bot.clocked_in_users[user_id]
    clock_in_time = current_session['time']
    current_time = datetime.utcnow()
    
    # Calculate time worked before break
    time_worked = (current_time - clock_in_time).total_seconds()
    
    # Remove from active sessions (pause timer)
    del bot.clocked_in_users[user_id]
    
    # Also pause break reminder system
    break_cog = bot.get_cog('BreakReminderSystem')
    if break_cog:
        break_cog.clock_out_user(user_id)
    
    embed = create_embed(
        "☕ Break Started",
        f"Enjoy your **{minutes}-minute** break!\n\nYour timer is paused. I'll notify you when it's time to clock back in.\n\n**Time worked before break:** {format_duration(int(time_worked))}",
        discord.Color.gold()
    )
    await interaction.response.send_message(embed=embed, ephemeral=True)
    
    # Wait for break duration
    await asyncio.sleep(minutes * 60)
    
    # Send break over notification
    try:
        break_over_embed = create_embed(
            "⏰ Break Over",
            f"Your {minutes}-minute break is over!\n\nUse `/clockin` when you're ready to resume work.",
            discord.Color.blue()
        )
        await interaction.user.send(embed=break_over_embed)
    except:
        # If DM fails, send to log channel
        break_over_embed.description = f"{interaction.user.mention}\n\n" + break_over_embed.description
        await send_to_log_channel(break_over_embed)

@bot.tree.command(name="mystats", description="View your personal work statistics")
async def my_stats(interaction: discord.Interaction):
    """View personal work statistics with comparisons"""
    user_id = interaction.user.id
    
    # Get user's sessions
    user_sessions = [s for s in bot.session_history if s['user_id'] == user_id]
    
    if not user_sessions:
        embed = create_embed(
            "📊 Your Statistics",
            "You haven't completed any work sessions yet!",
            discord.Color.blue()
        )
        await interaction.response.send_message(embed=embed, ephemeral=True)
        return
    
    # Calculate stats
    now = datetime.utcnow()
    week_ago = now - timedelta(days=7)
    two_weeks_ago = now - timedelta(days=14)
    
    # This week's hours
    this_week_sessions = [s for s in user_sessions if datetime.fromisoformat(s['clock_out']) > week_ago]
    this_week_hours = sum(s['duration_seconds'] for s in this_week_sessions) / 3600
    
    # Last week's hours
    last_week_sessions = [s for s in user_sessions if two_weeks_ago < datetime.fromisoformat(s['clock_out']) <= week_ago]
    last_week_hours = sum(s['duration_seconds'] for s in last_week_sessions) / 3600
    
    # Total hours
    total_hours = sum(s['duration_seconds'] for s in user_sessions) / 3600
    
    # Average session length
    avg_session = sum(s['duration_seconds'] for s in user_sessions) / len(user_sessions) / 3600
    
    # Calculate comparison
    if last_week_hours > 0:
        percent_change = ((this_week_hours - last_week_hours) / last_week_hours) * 100
        if percent_change > 0:
            comparison = f"📈 **+{percent_change:.1f}%** more than last week!"
        else:
            comparison = f"📉 **{percent_change:.1f}%** less than last week"
    else:
        comparison = "🆕 First week tracking!"
    
    # Find most productive day of week
    day_hours = {}
    for session in user_sessions:
        day = datetime.fromisoformat(session['clock_out']).strftime('%A')
        day_hours[day] = day_hours.get(day, 0) + session['duration_seconds']
    
    if day_hours:
        best_day = max(day_hours, key=day_hours.get)
        best_day_hours = day_hours[best_day] / 3600
    else:
        best_day = "N/A"
        best_day_hours = 0
    
    # Current streak
    streak = 0
    check_date = now.date()
    for i in range(30):  # Check last 30 days
        day_sessions = [s for s in user_sessions if datetime.fromisoformat(s['clock_out']).date() == check_date]
        if day_sessions:
            streak += 1
            check_date -= timedelta(days=1)
        else:
            break
    
    embed = create_embed(
        f"📊 Work Statistics for {interaction.user.display_name}",
        f"**This Week:** {format_duration(int(this_week_hours * 3600))}\n"
        f"{comparison}\n\n"
        f"**Last Week:** {format_duration(int(last_week_hours * 3600))}\n"
        f"**All Time:** {format_duration(int(total_hours * 3600))}\n"
        f"**Average Session:** {format_duration(int(avg_session * 3600))}\n\n"
        f"**Total Sessions:** {len(user_sessions)}\n"
        f"**Most Productive Day:** {best_day} ({format_duration(int(best_day_hours * 3600))})\n"
        f"**Current Streak:** {streak} day(s) 🔥",
        discord.Color.blue()
    )
    
    await interaction.response.send_message(embed=embed, ephemeral=True)

@bot.tree.command(name="weeklygraph", description="View a graph of total hours worked this week")
async def weekly_graph(interaction: discord.Interaction):
    """Generate a graph showing total hours worked per day this week"""
    await interaction.response.defer()
    
    # Get this week's sessions
    now = datetime.utcnow()
    week_ago = now - timedelta(days=7)
    week_sessions = [s for s in bot.session_history if datetime.fromisoformat(s['clock_out']) > week_ago]
    
    if not week_sessions:
        embed = create_embed(
            "📊 Weekly Graph",
            "No work sessions recorded this week!",
            discord.Color.blue()
        )
        await interaction.followup.send(embed=embed)
        return
    
    # Group by day
    daily_hours = {}
    for i in range(7):
        date = (now - timedelta(days=6-i)).date()
        daily_hours[date] = 0
    
    for session in week_sessions:
        date = datetime.fromisoformat(session['clock_out']).date()
        if date in daily_hours:
            daily_hours[date] += session['duration_seconds'] / 3600
    
    # Create graph
    plt.figure(figsize=(10, 6))
    dates = list(daily_hours.keys())
    hours = list(daily_hours.values())
    
    plt.bar(dates, hours, color='#5865F2', edgecolor='black', linewidth=1.2)
    plt.xlabel('Date', fontsize=12, fontweight='bold')
    plt.ylabel('Hours Worked', fontsize=12, fontweight='bold')
    plt.title('Total Hours Worked This Week', fontsize=14, fontweight='bold')
    plt.xticks(rotation=45)
    plt.grid(axis='y', alpha=0.3)
    plt.tight_layout()
    
    # Save to BytesIO
    buffer = BytesIO()
    plt.savefig(buffer, format='png', dpi=150, bbox_inches='tight')
    buffer.seek(0)
    plt.close()
    
    # Send graph
    file = discord.File(buffer, filename='weekly_graph.png')
    embed = create_embed(
        "📊 Weekly Work Hours",
        f"**Total this week:** {format_duration(int(sum(hours) * 3600))}",
        discord.Color.blue()
    )
    embed.set_image(url='attachment://weekly_graph.png')
    
    await interaction.followup.send(embed=embed, file=file)

@bot.tree.command(name="assign", description="Assign a task to a user")
@app_commands.describe(user="The user to assign the task to", task="Description of the task")
async def assign_task(interaction: discord.Interaction, user: discord.Member, task: str):
    """Assign a task to a user"""
    user_id = user.id
    
    if user_id not in bot.user_tasks:
        bot.user_tasks[user_id] = []
    
    new_task = {
        'description': task,
        'assigned_by': interaction.user.id,
        'assigned_at': datetime.utcnow().isoformat(),
        'completed': False
    }
    
    bot.user_tasks[user_id].append(new_task)
    bot.save_data()
    
    # Send to task channel
    task_embed = create_embed(
        "📝 New Task Assigned",
        f"**Assigned To:** {user.mention}\n**Assigned By:** {interaction.user.mention}\n**Task:** {task}",
        discord.Color.blue()
    )
    await send_to_task_channel(task_embed)
    
    # Respond to user
    response_embed = create_embed(
        "✅ Task Assigned",
        f"Task assigned to {user.mention}:\n\n{task}",
        discord.Color.green()
    )
    await interaction.response.send_message(embed=response_embed, ephemeral=True)

@bot.tree.command(name="tasks", description="View your tasks")
async def view_tasks(interaction: discord.Interaction):
    """View user's tasks"""
    user_id = interaction.user.id
    
    pending = get_pending_tasks(user_id)
    completed = get_completed_tasks(user_id)
    
    pending_list = "\n".join([f"⏳ {i+1}. {task['description']}" for i, task in enumerate(pending)])
    completed_list = "\n".join([f"✅ {task['description']}" for task in completed[-5:]])  # Last 5 completed
    
    if not pending_list:
        pending_list = "No pending tasks"
    if not completed_list:
        completed_list = "No completed tasks"
    
    embed = create_embed(
        "📋 Your Tasks",
        f"**Pending Tasks:**\n{pending_list}\n\n**Recently Completed:**\n{completed_list}",
        discord.Color.blue()
    )
    
    await interaction.response.send_message(embed=embed, ephemeral=True)

@bot.tree.command(name="complete", description="Mark a task as completed")
@app_commands.describe(task_number="The number of the task to mark as complete")
async def complete_task(interaction: discord.Interaction, task_number: int):
    """Mark a task as completed"""
    user_id = interaction.user.id
    pending = get_pending_tasks(user_id)
    
    if task_number < 1 or task_number > len(pending):
        embed = create_embed(
            "❌ Invalid Task Number",
            f"Please provide a valid task number (1-{len(pending)})",
            discord.Color.red()
        )
        await interaction.response.send_message(embed=embed, ephemeral=True)
        return
    
    task = pending[task_number - 1]
    task['completed'] = True
    task['completed_at'] = datetime.utcnow().isoformat()
    bot.save_data()
    
    # Send to task channel
    task_embed = create_embed(
        "✅ Task Completed",
        f"**User:** {interaction.user.mention}\n**Task:** {task['description']}",
        discord.Color.green()
    )
    await send_to_task_channel(task_embed)
    
    # Respond to user
    response_embed = create_embed(
        "✅ Task Marked Complete",
        f"Task completed:\n\n{task['description']}",
        discord.Color.green()
    )
    await interaction.response.send_message(embed=response_embed, ephemeral=True)

@bot.tree.command(name="remind", description="Set a reminder")
@app_commands.describe(minutes="Minutes until reminder", message="Reminder message")
async def set_reminder(interaction: discord.Interaction, minutes: int, message: str):
    """Set a reminder"""
    if minutes < 1 or minutes > 1440:  # Max 24 hours
        embed = create_embed(
            "❌ Invalid Time",
            "Please set a reminder between 1 and 1440 minutes (24 hours)",
            discord.Color.red()
        )
        await interaction.response.send_message(embed=embed, ephemeral=True)
        return
    
    reminder_time = datetime.utcnow() + timedelta(minutes=minutes)
    
    embed = create_embed(
        "⏰ Reminder Set",
        f"I'll remind you in **{minutes} minute(s)**:\n\n{message}",
        discord.Color.blue()
    )
    await interaction.response.send_message(embed=embed, ephemeral=True)
    
    # Schedule reminder
    await asyncio.sleep(minutes * 60)
    
    reminder_embed = create_embed(
        "⏰ Reminder",
        message,
        discord.Color.gold()
    )
    
    try:
        await interaction.user.send(embed=reminder_embed)
    except:
        # Fallback to log channel
        reminder_embed.description = f"{interaction.user.mention}\n\n{message}"
        await send_to_log_channel(reminder_embed)

@bot.tree.command(name="status", description="View who is currently clocked in")
async def view_status(interaction: discord.Interaction):
    """View current clock-in status"""
    if not bot.clocked_in_users:
        embed = create_embed(
            "📊 Work Status",
            "No one is currently clocked in.",
            discord.Color.blue()
        )
        await interaction.response.send_message(embed=embed)
        return
    
    current_time = datetime.utcnow()
    status_list = []
    
    for user_id, data in bot.clocked_in_users.items():
        user = await bot.fetch_user(user_id)
        duration = (current_time - data['time']).total_seconds()
        status_list.append(f"🟢 {user.mention} - **{format_duration(int(duration))}**")
    
    embed = create_embed(
        "📊 Work Status",
        "\n".join(status_list),
        discord.Color.green()
    )
    
    await interaction.response.send_message(embed=embed)

@bot.tree.command(name="weeklyreport", description="View weekly work hours report")
async def weekly_report(interaction: discord.Interaction):
    """View weekly report"""
    if not bot.weekly_hours:
        embed = create_embed(
            "📈 Weekly Report",
            "No work hours recorded this week.",
            discord.Color.blue()
        )
        await interaction.response.send_message(embed=embed)
        return
    
    report_lines = []
    total_hours = 0
    
    for user_id, hours in sorted(bot.weekly_hours.items(), key=lambda x: x[1], reverse=True):
        try:
            user = await bot.fetch_user(user_id)
            report_lines.append(f"{user.mention}: **{format_duration(int(hours * 3600))}**")
            total_hours += hours
        except:
            continue
    
    embed = create_embed(
        "📈 Weekly Work Hours Report",
        "\n".join(report_lines) + f"\n\n**Total:** {format_duration(int(total_hours * 3600))}",
        discord.Color.blue()
    )
    
    await interaction.response.send_message(embed=embed)

@bot.event
async def on_ready():
    print(f'Logged in as {bot.user} (ID: {bot.user.id})')
    print('------')

    # Send bot activated message
    if LOG_CHANNEL_ID:
        channel = bot.get_channel(LOG_CHANNEL_ID)
        if channel:
            embed = create_embed(
                " 🟢  Bot Activated"
                "Bot is now online and ready!",
                discord.color.green()
            )
            await channel.send(embed=embed)
            
    
    # Sync slash commands
    guild = discord.Object(id=1463949128164835423)
    await bot.tree.sync(guild=guild)
    print("commands synced!")
    
    # Load the break reminder cog
    await bot.load_extension('reminder')
    print("Break reminder system loaded!")
    
    # Start background tasks
    if not hourly_reminder_task.is_running():
        hourly_reminder_task.start(bot)
   # if not weekly_report_task.is_running():
       # weekly_report_task.start(bot)

# Run the bot
if __name__ == "__main__":
    bot.run(TOKEN)

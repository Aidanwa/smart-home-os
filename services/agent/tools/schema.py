from typing import List, Dict, Any

def get_agent_tools(has_spotify: bool = False, health: bool = False, calendar: bool = False,
                    todo: bool = False) -> List[Dict[str, Any]]:
    """
    Returns the dynamic list of tools available to the LLM agent.
    Conditionally injects Spotify tools if the user has linked their account, and the health tools
    if they turned on health access for the assistant (numbers only: never the journal or photos).
    """
    # Base Tools (Always available)
    tools = [
        {
            "name": "set_device_state",
            "description": "Changes the physical state of one or multiple smart home devices simultaneously. Can apply different states to different devices in a single call.",
            "parameters": {
                "type": "object",
                "properties": {
                    "commands": {
                        "type": "array",
                        "description": "A list of device state changes to apply.",
                        "items": {
                            "type": "object",
                            "properties": {
                                "device": {
                                    "type": "string",
                                    "description": "The exact friendly_name of the device from the context."
                                },
                                "state": {
                                    "type": "object",
                                    "description": "A dictionary of the properties to change. E.g., {'state': 'ON', 'brightness': 254}. Colour bulbs: {'color': {'hex': '#ff0000'}} (not with color_temp). Effects: {'effect': 'blink'}."
                                }
                            },
                            "required": ["device", "state"]
                        }
                    }
                },
                "required": ["commands"]
            }
        },
        {
            "name": "update_memory",
            "description": "Applies targeted diff operations to the user's long-term memory array. Allows adding new facts, updating inaccurate facts, or removing stale facts.",
            "parameters": {
                "type": "object",
                "properties": {
                    "operations": {
                        "type": "array",
                        "description": "A list of targeted updates to apply to the user's long-term profile.",
                        "items": {
                            "type": "object",
                            "properties": {
                                "op": {
                                    "type": "string",
                                    "enum": ["add", "update", "remove"],
                                    "description": "The type of operation to perform: 'add', 'update', or 'remove'."
                                },
                                "fact_id": {
                                    "type": ["integer", "null"],
                                    "description": "The index/ID of the fact being modified or removed. Leave null when adding a new fact."
                                },
                                "content": {
                                    "type": ["string", "null"],
                                    "description": "The textual content of the preference or fact. Leave null when removing."
                                }
                            },
                            "required": ["op"]
                        }
                    }
                },
                "required": ["operations"]
            }
        },
        {
            "name": "get_weather",
            "description": "Get weather information from weather.gov with control over time. ALWAYS use your local timezone in timestamps, NEVER use UTC unless explicitly requested.",
            "parameters": {
                "type": "object",
                "properties": {
                    "loc": {
                        "type": "string",
                        "description": "Either 'home' or 'lat,lon' (e.g., '38.9,-77.0').",
                        "default": "home"
                    },
                    "type": {
                        "type": "string",
                        "enum": ["hourly", "daily"],
                        "description": "Whether to return day/night data or hourly data. To get night data use 11pm. To get day data, use noon.",
                        "default": "daily"
                    },
                    "time": {
                        "type": "string",
                        "description": f"ISO-8601 timestamp in local timezone with offset (e.g., '2025-11-12T18:00:00-05:00'). MUST include timezone offset. For current weather, use 'now'.",
                        "default": "now"
                    }
                },
                "required": ["loc", "time", "type"]
            }
        }
    ]

    # Routine tools (always available). Short names save tokens; the format lives in rt_format.
    NO_ARGS = {"type": "object", "properties": {}, "required": [], "additionalProperties": False}
    tools.extend([
        {
            "name": "rt_format",
            "description": "Get the JSON format for routines (schedules/automations, reminders, phone notifications). Call this before rt_save.",
            "parameters": NO_ARGS,
        },
        {
            "name": "rt_list",
            "description": "List the household's routines and pending reminders with ids, next run, last result and full definitions. Use before editing, enabling, running or deleting one.",
            "parameters": NO_ARGS,
        },
        {
            "name": "rt_save",
            "description": "Create a routine (id null) or update one (id from rt_list; send only the fields that change, e.g. just triggers). Use device/group names. After saving, read back what it does in one short sentence.",
            "parameters": {
                "type": "object",
                "properties": {
                    "routine": {"type": "string", "description": "The routine as a JSON object string (see rt_format)."},
                    "id": {"type": ["string", "null"], "description": "Routine id to replace, or null to create."},
                },
                "required": ["routine", "id"],
                "additionalProperties": False,
            },
        },
        {
            "name": "rt_enable",
            "description": "Turn a routine on or off (e.g. 'skip the wake-up routine').",
            "parameters": {
                "type": "object",
                "properties": {"id": {"type": "string"}, "enabled": {"type": "boolean"}},
                "required": ["id", "enabled"],
                "additionalProperties": False,
            },
        },
        {
            "name": "rt_run",
            "description": "Run a routine now.",
            "parameters": {
                "type": "object",
                "properties": {"id": {"type": "string"}},
                "required": ["id"],
                "additionalProperties": False,
            },
        },
        {
            "name": "rt_delete",
            "description": "Delete a routine. Call with confirmed=false first, ask the user, and only call again with confirmed=true after they say yes.",
            "parameters": {
                "type": "object",
                "properties": {"id": {"type": "string"}, "confirmed": {"type": "boolean"}},
                "required": ["id", "confirmed"],
                "additionalProperties": False,
            },
        },
    ])

    # Conditionally inject Spotify tools
    if has_spotify:
        spotify_tools = [
            {
                "name": "spot_play",
                "description": "Start playback of specific music on a device. Give track URIs in 'uris', OR an album/playlist/artist URI in 'ctx', OR a search 'q'. Set every unused field to null. Don't call repeatedly: if it returns an error saying playback didn't start, tell the user instead of retrying.",
                "parameters": {
                    "type": "object",
                    "properties": {
                        "dev": {
                            "type": "string",
                            "description": "Device name substring or device_id."
                        },
                        "uris": {
                            "type": ["array", "null"],
                            "items": {"type": "string"},
                            "description": "Track URIs only ('spotify:track:...'). Never artist/album/playlist URIs. Null if using ctx or q."
                        },
                        "ctx": {
                            "type": ["string", "null"],
                            "description": "One album/playlist/artist URI ('spotify:album:...'). Never a track URI. Null if using uris or q."
                        },
                        "q": {
                            "type": ["string", "null"],
                            "description": "Search query to play the top result (e.g. 'lofi beats'). Null if uris or ctx is given."
                        },
                        "q_type": {
                            "type": ["string", "null"],
                            "enum": ["track", "album", "playlist", "artist", None],
                            "description": "Result type for q. Null if q is null."
                        },
                        "pos": {
                            "type": ["integer", "null"],
                            "description": "Start position in ms. Null to start from the beginning."
                        }
                    },
                    "required": ["dev", "uris", "ctx", "q", "q_type", "pos"],
                    "additionalProperties": False
                }
            },
            {
                "name": "spot_ctrl",
                "description": "Unified transport, device, and volume controls: resume, pause, skip, shuffle, repeat, volume, or transfer playback to another speaker. Use 'resume' (not 'next') when the user just says play/continue/unpause. Set every field the chosen cmd doesn't use to null.",
                "parameters": {
                    "type": "object",
                    "properties": {
                        "cmd": {
                            "type": "string",
                            "enum": ["resume", "pause", "next", "previous", "shuffle", "repeat", "volume", "transfer"],
                            "description": "The control action to execute."
                        },
                        "dev": {
                            "type": ["string", "null"],
                            "description": "Device name substring or device_id. Required for 'transfer'; otherwise null to act on the active device."
                        },
                        "shuf": {
                            "type": ["boolean", "null"],
                            "description": "Only for cmd='shuffle': true = on, false = off. Otherwise null."
                        },
                        "rep": {
                            "type": ["string", "null"],
                            "enum": ["track", "context", "off", None],
                            "description": "Only for cmd='repeat': 'track' repeats the song, 'context' the album/playlist, 'off'. Otherwise null."
                        },
                        "vol": {
                            "type": ["integer", "null"],
                            "description": "Only for cmd='volume': target volume 0-100. Otherwise null."
                        },
                        "play": {
                            "type": ["boolean", "null"],
                            "description": "Only for cmd='transfer': true to start playing on the new device, false to keep it paused. Otherwise null."
                        }
                    },
                    "required": ["cmd", "dev", "shuf", "rep", "vol", "play"],
                    "additionalProperties": False
                }
            },
            {
                "name": "spot_info",
                "description": "Get highly detailed playback state, including exact track progress, shuffle/repeat status, and the upcoming track queue.",
                "parameters": {
                    "type": "object",
                    "properties": {},
                    "required": []
                }
            },
            {
                "name": "spot_search",
                "description": "Search for tracks, albums, artists, or playlists.\nADVANCED SYNTAX:\n- Use 'field:value' pairs for precision (e.g., 'artist:Daft Punk', 'track:One More Time').\n- Date ranges: 'year:1990-2000'.\n- Genre: 'genre:electronic'.\nAlways use this to retrieve the specific 'uri' before passing it to 'spot_play'.",
                "parameters": {
                    "type": "object",
                    "properties": {
                        "q": {
                            "type": "string", 
                            "description": "The search term, including optional field filters like 'artist:', 'track:', 'year:', or 'genre:'."
                        },
                        "types": {
                            "type": "array",
                            "items": {
                                "type": "string", 
                                "enum": ["track", "album", "artist", "playlist"]
                            },
                            "description": "Types of results to search for. Default is ['track']."
                        },
                        "limit": {
                            "type": "integer", 
                            "description": "Number of results per type (max 5). Default is 3."
                        }
                    },
                    "required": ["q"]
                }
            },
            {
                "name": "spot_queue",
                "description": "Add a specific track, album, or playlist to the user's upcoming playback queue. Does NOT interrupt the currently playing music. Requires a valid Spotify URI.",
                "parameters": {
                    "type": "object",
                    "properties": {
                        "uri": {
                            "type": "string", 
                            "description": "The exact Spotify URI of the item to queue (e.g., 'spotify:track:123456...')."
                        }
                    },
                    "required": ["uri"]
                }
            },
            {
                "name": "spot_search_playlist",
                "description": "Search the user's saved Spotify playlists by name to get the exact 'uri' to play. ALWAYS use this before playing a user's playlist. "
                "This method does substring matching, token intersection, and fuzz similarity on the query term to find results. It returns the top 5 or less closest matches."
                "This is the only way to find playlists that are private to the user. "
                "Prioritize searching with this tool when the user requests a playlist. only use lowercase, normalizes all names to lowercase.",
                "parameters": {
                    "type": "object",
                    "properties": {
                        "query": {
                            "type": "string", 
                            "description": "The name of the playlist to search for (e.g., 'Chill Vibes'). This is a fuzzy match and will return the top 5 most similar playlists"
                        },
                        "force_reload": {
                            "type": "boolean",
                            "description": "Set to True ONLY if the user explicitly mentions they just created or saved a new playlist today, or you can't find a playlist they say they have. Otherwise, it will default to False."
                        }
                    },
                    "required": ["query"]
                }
            },
        ]
        tools.extend(spotify_tools)

    if health:
        tools.extend(health_tools())

    if calendar:
        tools.extend(calendar_tools())

    if todo:
        tools.extend(todo_tools())

    return tools


def todo_tools() -> List[Dict[str, Any]]:
    """The user's own to-do list, ranked "Eat That Frog" style (offered only if they turned on to-do
    access; tools/todo_api.py)."""
    n = ["string", "null"]
    imp = {"type": n, "enum": ["A", "B", "C", "D", "E", None],
           "description": "A must do (serious consequences), B should, C nice to do, D delegate, E drop. Add: null = B."}
    eff = {"type": n, "enum": ["easy", "medium", "hard", None], "description": "How hard or dreaded. Add: null = medium."}
    due = {"type": n, "description": "YYYY-MM-DD" }
    add_props = {"title": {"type": "string"}, "importance": imp, "effort": eff, "due_date": due, "notes": {"type": n}}
    upd_props = {"id": {"type": "string"}, "title": {"type": n}, "importance": imp, "effort": eff,
                 "due_date": {"type": n, "description": "YYYY-MM-DD, or NONE to clear."},
                 "notes": {"type": n, "description": "Replaces the notes (\"\" clears)."},
                 "status": {"type": n, "enum": ["open", "done", "dropped", None], "description": "dropped = remove it."},
                 "frog": {"type": n, "enum": ["today", "tomorrow", None], "description": "Make it that day's frog."}}
    return [
        {
            "name": "todo_list",
            "description": "The user's to-do list: today's frog (do it first) and open items best first, with ids.",
            "parameters": {"type": "object", "properties": {"include_done": {"type": ["boolean", "null"], "description": "Also what's done today."}},
                           "required": ["include_done"], "additionalProperties": False},
        },
        {
            "name": "todo_add",
            "description": "Add to the user's to-do list. Only set importance, effort or a date if they said or it's obvious.",
            "parameters": {"type": "object", "properties": add_props, "required": list(add_props), "additionalProperties": False},
        },
        {
            "name": "todo_done",
            "description": "Tick a to-do off (id from todo_list).",
            "parameters": {"type": "object", "properties": {"id": {"type": "string"}}, "required": ["id"], "additionalProperties": False},
        },
        {
            "name": "todo_update",
            "description": "Change, drop, reopen or make a frog of a to-do (id from todo_list). Null fields stay.",
            "parameters": {"type": "object", "properties": upd_props, "required": list(upd_props), "additionalProperties": False},
        },
    ]


def calendar_tools() -> List[Dict[str, Any]]:
    """The user's own calendar (offered only if they turned on calendar access; tools/calendar_api.py)."""
    s, n = "string", ["string", "null"]
    t = 'Local time: "YYYY-MM-DD" (all-day) or "YYYY-MM-DDTHH:MM".'
    edit_fields = {
        "title": {"type": n},
        "start": {"type": n, "description": t},
        "end": {"type": n, "description": "Last day for all-day events. Null: keep the length."},
        "all_day": {"type": ["boolean", "null"]},
        "calendar": {"type": n, "description": "Calendar name; null = Personal (add) or unchanged (update)."},
        "repeat": {"type": n, "description": "RRULE, e.g. FREQ=WEEKLY;BYDAY=TU or FREQ=MONTHLY;BYMONTHDAY=1. Update: NONE stops it."},
        "location": {"type": n},
        "notes": {"type": n, "description": "Replaces the notes (update: \"\" clears)."},
        "alert_min": {"type": ["integer", "null"], "description": "Alert this many minutes before (all-day: whole days before, at 9:00). Update: -1 removes."},
    }
    add_props = {"title": {"type": s}, "start": {"type": s, "description": t}, "all_day": {"type": "boolean"},
                 **{k: v for k, v in edit_fields.items() if k not in ("title", "start", "all_day")}}
    upd_props = {"id": {"type": s}, "occurrence": {"type": n, "description": "Only this occurrence of a repeating event (its occurrence value)."},
                 **edit_fields}
    return [
        {
            "name": "cal_list",
            "description": "The user's calendar events (repeating ones as occurrences, with id and occurrence). "
                           "Birthdays are in the Birthdays calendar, with 'turns' = age.",
            "parameters": {
                "type": "object",
                "properties": {
                    "start": {"type": n, "description": "Null = today. " + t},
                    "end": {"type": n, "description": "Null = 7 days after start. A date includes that day."},
                    "calendar": {"type": n, "description": "One calendar's name, or null for all."},
                    "query": {"type": n, "description": "Text to find in title, place or notes."},
                },
                "required": ["start", "end", "calendar", "query"],
                "additionalProperties": False,
            },
        },
        {
            "name": "cal_add",
            "description": "Add an event to the user's calendar.",
            "parameters": {"type": "object", "properties": add_props, "required": list(add_props), "additionalProperties": False},
        },
        {
            "name": "cal_update",
            "description": "Change an event (id from cal_list). Null fields stay as they are.",
            "parameters": {"type": "object", "properties": upd_props, "required": list(upd_props), "additionalProperties": False},
        },
        {
            "name": "cal_delete",
            "description": "Delete an event, or with scope 'this' one occurrence of a repeating one. "
                           "Ask before deleting all of a repeating event.",
            "parameters": {
                "type": "object",
                "properties": {"id": {"type": s}, "occurrence": {"type": n}, "scope": {"type": s, "enum": ["this", "all"]}},
                "required": ["id", "occurrence", "scope"],
                "additionalProperties": False,
            },
        },
        {
            "name": "cal_birthday",
            "description": "Add or update someone's birthday (yearly, reminders a week before and on the day). "
                           "Gift ideas go in notes, which replace the old ones: read them with cal_list first.",
            "parameters": {
                "type": "object",
                "properties": {
                    "name": {"type": s},
                    "date": {"type": s, "description": "MM-DD"},
                    "year": {"type": ["integer", "null"], "description": "Birth year, if known."},
                    "notes": {"type": n, "description": "Null leaves the notes as they are."},
                },
                "required": ["name", "date", "year", "notes"],
                "additionalProperties": False,
            },
        },
    ]


def health_tools() -> List[Dict[str, Any]]:
    from tools.health_api import MUSCLE_KEYS, WORKOUT_FORMAT
    metrics = ["weight", "steps", "caffeine", "alcohol", "water", "creatine", "protein_intake", "mood", "energy", "stress", "screen_time",
               "sleep", "rest_day"]
    tools = [
        {
            "name": "health_get",
            "description": "The user's own health overview: daily values (steps, caffeine mg, alcohol drinks, water glasses, creatine g, protein_intake g eaten, "
                           "mood/energy/stress 1-5, screen time, sleep and time outside in minutes), weight trend (kg), workouts "
                           "(incl. sports), goals and today's progress. A day runs 4 am to 4 am. "
                           "For questions about their fitness, habits or a recap. Answer in the units in show_user_in. "
                           "muscles=true instead returns strength sets per week per muscle group against their targets, "
                           "and balance pairs (push/pull, quads/hamstrings...): for 'what am I neglecting' questions.",
            "parameters": {
                "type": "object",
                "properties": {"days": {"type": ["integer", "null"], "description": "How many days back, 1-90 (default 7)."},
                               "muscles": {"type": ["boolean", "null"], "description": "true for muscle group volume."}},
                "required": ["days", "muscles"],
                "additionalProperties": False,
            },
        },
        {
            "name": "health_log",
            "description": "Record the user's readings: caffeine (mg; coffee about 95, espresso 65, tea 45), alcohol (standard "
                           "drinks), water (8 oz glasses; a 16.9 oz bottle is about 2), creatine (g), protein_intake (g of protein eaten; estimate common foods, e.g. 2 eggs 12, chicken breast 30 per 100 g), mood/energy/stress (1-5, ask if "
                           "unclear), weight (kg), screen_time (minutes), steps, sleep (minutes; time = when they woke), rest_day "
                           "(value 1, today only: a planned day off training). Anything before 4 am counts towards the day before.",
            "parameters": {
                "type": "object",
                "properties": {
                    "entries": {
                        "type": "array",
                        "items": {
                            "type": "object",
                            "properties": {
                                "metric": {"type": "string", "enum": metrics},
                                "value": {"type": "number"},
                                "label": {"type": ["string", "null"], "description": "What it was, e.g. 'coffee', 'beer'."},
                                "time": {"type": ["string", "null"], "description": "ISO 8601 with offset, or null for now."},
                            },
                            "required": ["metric", "value", "label", "time"],
                            "additionalProperties": False,
                        },
                    },
                },
                "required": ["entries"],
                "additionalProperties": False,
            },
        },
        {
            "name": "health_workout",
            "description": "Log a workout the user did. " + WORKOUT_FORMAT,
            "parameters": {
                "type": "object",
                "properties": {"workout": {"type": "string", "description": "The workout as a JSON object string."}},
                "required": ["workout"],
                "additionalProperties": False,
            },
        },
    ]
    tools.append({
        "name": "health_exercise_save",
        "description": "Add an exercise to the user's list, or change one (name, kind, category, equipment, muscles). "
                       "Can't delete or hide. Muscle keys: " + MUSCLE_KEYS + ". A muscle with heads in brackets means all of "
                       "them; name a head only when the movement favours it. Say what you saved.",
        "parameters": {
            "type": "object",
            "properties": {
                "exercise": {"type": ["string", "null"], "description": "The existing exercise to change; null adds a new one."},
                "name": {"type": ["string", "null"], "description": "New exercise's name, or a new name for the existing one."},
                "kind": {"type": ["string", "null"], "enum": ["strength", "cardio", "sport", None]},
                "category": {"type": ["string", "null"], "enum": ["push", "pull", "legs", "core", "full_body", None],
                             "description": "Strength only."},
                "equipment": {"type": ["string", "null"], "enum": ["barbell", "dumbbell", "machine", "cable", "bodyweight",
                                                                    "kettlebell", "band", "other", None]},
                "main": {"type": ["array", "null"], "items": {"type": "string"}, "description": "Muscles it mainly works (replaces the list)."},
                "helps": {"type": ["array", "null"], "items": {"type": "string"}, "description": "Muscles that assist (replaces the list)."},
            },
            "required": ["exercise", "name", "kind", "category", "equipment", "main", "helps"],
            "additionalProperties": False,
        },
    })
    tools.insert(1, {
        "name": "health_exercise",
        "description": "One exercise's recent sessions (sets, weights, e1RM, volume; pace and distance for cardio; time for sports), the "
                       "user's best in them, and the muscles it works. For 'how's my bench going' or progress questions.",
        "parameters": {
            "type": "object",
            "properties": {
                "name": {"type": "string", "description": "The exercise, e.g. 'bench press' or 'run'."},
                "sessions": {"type": ["integer", "null"], "description": "How many recent sessions, 1-50 (default 10)."},
            },
            "required": ["name", "sessions"],
            "additionalProperties": False,
        },
    })
    return tools
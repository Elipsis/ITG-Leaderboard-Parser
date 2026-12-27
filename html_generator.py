import yaml
from collections import Counter
from datetime import datetime
from pathlib import Path
import re
from jinja2 import Environment, FileSystemLoader

# Directories
SCRIPT_DIR = Path(__file__).resolve().parent

#OUTPUT
SONG_CATALOG_PATH = SCRIPT_DIR / "Output" / "Song Leaderboard Tree.yaml"
COURSE_CATALOG_PATH = SCRIPT_DIR / "Output" / "Course Leaderboard Tree.yaml"
PLAYERS_PATH = SCRIPT_DIR / "Output" / "Player Data.yaml"
FOLDER_WHITELIST_PATH = SCRIPT_DIR / "Input" / "Song Folder Whitelist.yaml"
COURSE_PACK_WHITELIST_PATH = SCRIPT_DIR / "Input" / "Course Pack Whitelist.yaml"
SONG_DIFFICULTIES_PATH = SCRIPT_DIR / "Input" / "Song Difficulties.yaml"
COURSE_DIFFICULTIES_PATH = SCRIPT_DIR / "Input" / "Course Difficulties.yaml"
UNRATED_CHARTS_PATH = SCRIPT_DIR / "Output" / "Unrated Charts.txt"

#HTML
OUTPUT_HTML = SCRIPT_DIR / "docs" / "index.html"
SOURCE_CSS = SCRIPT_DIR / "Input" / "leaderboard.css"
OUTPUT_CSS = OUTPUT_HTML.parent / "leaderboard.css"

DIFFICULTY_ORDER = ("Novice", "Easy", "Medium", "Hard", "Expert", "Edit")
DIFFICULTY_RANK = {difficulty: rank for rank, difficulty in enumerate(DIFFICULTY_ORDER)}
DIFFICULTY_NAME_ALIASES = {"beginner": "Novice", "challenge": "Expert"}
GRADE_ORDER = tuple(f"Tier{tier:02d}" for tier in range(17, 0, -1))
COMBO_ORDER = ("No Combo", "FC", "SDG", "1G", "FEC", "SDE", "1E", "FFC")
COMBO_AWARD_LABELS = {
    "FullComboW3": "FC",
    "SingleDigitW3": "SDG",
    "OneW3": "1G",
    "FullComboW2": "FEC",
    "SingleDigitW2": "SDE",
    "OneW2": "1E",
    "FullComboW1": "FFC",
}
COMBO_AWARD_BY_LABEL = {label: award for award, label in COMBO_AWARD_LABELS.items()}
PLAYER_PROFILE_SCORE_LIMIT = 20

def load_yaml_data():
    """Loads compiled databases directly from your output files."""
    with open(SONG_CATALOG_PATH, "r", encoding="utf-8") as f:
        song_catalog = yaml.safe_load(f)
    with open(COURSE_CATALOG_PATH, "r", encoding="utf-8") as f:
        course_catalog = yaml.safe_load(f)
    with open(PLAYERS_PATH, "r", encoding="utf-8") as f:
        players = yaml.safe_load(f)
    with open(FOLDER_WHITELIST_PATH, "r", encoding="utf-8") as f:
        folder_whitelist = yaml.safe_load(f)
    with open(COURSE_PACK_WHITELIST_PATH, "r", encoding="utf-8") as f:
        course_pack_whitelist = yaml.safe_load(f)
    return song_catalog, course_catalog, players, folder_whitelist, course_pack_whitelist

def build_song_difficulty_meters(difficulty_catalog):
    meters = {}
    for section in difficulty_catalog:
        for folder in section["folders"]:
            for song in folder["songs"]:
                for chart_type in ("single", "double"):
                    for difficulty, meter in song[f"difficulties_{chart_type}"].items():
                        key = (
                            section["section_name"],
                            folder["folder_name"],
                            song["song_title"],
                            chart_type,
                            difficulty,
                        )
                        meters[key] = meter
    return meters

def build_course_difficulty_meters(difficulty_catalog):
    meters = {}
    for classification in difficulty_catalog:
        for pack in classification["packs"]:
            for course in pack["courses"]:
                identity = (
                    classification["classification_name"],
                    pack["pack_name"],
                    course["course_name"],
                )
                # CRS #METER values apply to the course regardless of chart mode.
                for difficulty, meter in course["difficulties_single"].items():
                    for chart_type in ("single", "double"):
                        meters[(*identity, chart_type, difficulty)] = meter
                for difficulty, meter in course["difficulties_double"].items():
                    meters[(*identity, "double", difficulty)] = meter
    return meters

def normalize_difficulty_name(difficulty):
    if not isinstance(difficulty, str) or not difficulty.strip():
        return difficulty

    label = difficulty.strip()
    return DIFFICULTY_NAME_ALIASES.get(label.casefold(), label)

def get_score_meter(score, meter_lookup, identity_keys):
    identity = tuple(score.get(key) for key in identity_keys)
    difficulty = score.get("difficulty")
    meter_key = (*identity, score.get("type"), difficulty)
    meter = meter_lookup.get(meter_key)
    if meter is not None:
        return meter

    normalized_difficulty = normalize_difficulty_name(difficulty)
    if normalized_difficulty == difficulty:
        return None
    return meter_lookup.get((*identity, score.get("type"), normalized_difficulty))

def build_meter_distribution(
    scores,
    meter_lookup,
    identity_keys,
    chart_type,
    machine_records_only=False,
):
    meter_counts = Counter()
    seen_charts = set()

    for score in scores:
        if score.get("type") != chart_type:
            continue
        if machine_records_only and score.get("position") != 1:
            continue

        identity = tuple(score.get(key) for key in identity_keys)
        difficulty = normalize_difficulty_name(score.get("difficulty"))
        chart_key = (*identity, chart_type, difficulty)
        if chart_key in seen_charts:
            continue

        meter = get_score_meter(score, meter_lookup, identity_keys)
        if meter is None:
            continue
        seen_charts.add(chart_key)
        if not isinstance(meter, (int, float)) or meter < 1 or not float(meter).is_integer():
            raise ValueError(f"Expected a positive integer chart meter, got {meter!r}")

        meter_counts[(int(meter), difficulty)] += 1

    if not meter_counts:
        return []

    distributions = []
    for meter in range(1, max(value for value, _difficulty in meter_counts) + 1):
        segments = [
            {"difficulty": difficulty, "count": meter_counts[(meter, difficulty)]}
            for difficulty in DIFFICULTY_ORDER
            if meter_counts[(meter, difficulty)]
        ]
        distributions.append({
            "meter": meter,
            "count": sum(segment["count"] for segment in segments),
            "segments": segments,
        })
    return distributions

def build_grade_distribution(
    scores,
    identity_keys,
    chart_type,
    machine_records_only=False,
):
    grade_counts = Counter()
    seen_charts = set()

    for score in scores:
        if score.get("type") != chart_type:
            continue
        if machine_records_only and score.get("position") != 1:
            continue

        grade = score.get("grade")
        if grade not in GRADE_ORDER:
            continue

        identity = tuple(score.get(key) for key in identity_keys)
        source_difficulty = score.get("difficulty")
        difficulty = normalize_difficulty_name(source_difficulty)
        if difficulty not in DIFFICULTY_ORDER:
            continue
        chart_key = (*identity, chart_type, difficulty)
        if chart_key in seen_charts:
            continue
        seen_charts.add(chart_key)
        grade_counts[(grade, difficulty)] += 1

    if not grade_counts:
        return []

    highest_grade = max(GRADE_ORDER.index(grade) for grade, _ in grade_counts)
    distributions = []
    for grade in GRADE_ORDER[:highest_grade + 1]:
        segments = [
            {"difficulty": difficulty, "count": grade_counts[(grade, difficulty)]}
            for difficulty in DIFFICULTY_ORDER
            if grade_counts[(grade, difficulty)]
        ]
        distributions.append({
            "grade": grade,
            "count": sum(segment["count"] for segment in segments),
            "segments": segments,
        })
    return distributions

def build_combo_distribution(
    scores,
    identity_keys,
    chart_type,
    machine_records_only=False,
):
    combo_counts = Counter()
    seen_charts = set()

    for score in scores:
        if score.get("type") != chart_type:
            continue
        if machine_records_only and score.get("position") != 1:
            continue

        identity = tuple(score.get(key) for key in identity_keys)
        source_difficulty = score.get("difficulty")
        difficulty = normalize_difficulty_name(source_difficulty)
        if difficulty not in DIFFICULTY_ORDER:
            continue
        chart_key = (*identity, chart_type, difficulty)
        if chart_key in seen_charts:
            continue
        seen_charts.add(chart_key)

        combo = COMBO_AWARD_LABELS.get(score.get("award"), "No Combo")
        combo_counts[(combo, difficulty)] += 1

    if not combo_counts:
        return []

    distributions = []
    for combo in COMBO_ORDER:
        segments = [
            {"difficulty": difficulty, "count": combo_counts[(combo, difficulty)]}
            for difficulty in DIFFICULTY_ORDER
            if combo_counts[(combo, difficulty)]
        ]
        distributions.append({
            "combo": combo,
            "count": sum(segment["count"] for segment in segments),
            "segments": segments,
        })
    return distributions

def build_combo_meter_distribution(
    scores,
    meter_lookup,
    identity_keys,
    chart_type,
    machine_records_only=False,
):
    combo_counts = Counter()
    seen_charts = set()

    for score in scores:
        if score.get("type") != chart_type:
            continue
        if machine_records_only and score.get("position") != 1:
            continue

        identity = tuple(score.get(key) for key in identity_keys)
        difficulty = normalize_difficulty_name(score.get("difficulty"))
        if difficulty not in DIFFICULTY_ORDER:
            continue
        chart_key = (*identity, chart_type, difficulty)
        if chart_key in seen_charts:
            continue

        meter = get_score_meter(score, meter_lookup, identity_keys)
        if meter is None:
            continue
        seen_charts.add(chart_key)
        if not isinstance(meter, (int, float)) or meter < 1 or not float(meter).is_integer():
            raise ValueError(f"Expected a positive integer chart meter, got {meter!r}")

        combo = COMBO_AWARD_LABELS.get(score.get("award"), "No Combo")
        combo_counts[(int(meter), combo)] += 1

    if not combo_counts:
        return []

    distributions = []
    # COMBO_ORDER is weakest-to-strongest; the chart's reversed stack puts FFC at the top.
    for meter in range(1, max(value for value, _combo in combo_counts) + 1):
        segments = [
            {
                "combo": combo,
                "award": COMBO_AWARD_BY_LABEL.get(combo),
                "count": combo_counts[(meter, combo)],
            }
            for combo in COMBO_ORDER
            if combo_counts[(meter, combo)]
        ]
        distributions.append({
            "meter": meter,
            "count": sum(segment["count"] for segment in segments),
            "segments": segments,
        })
    return distributions

def build_unrated_chart_report(song_catalog, course_catalog, song_meters, course_meters):
    unrated_songs = []
    for section in song_catalog:
        for folder in section["folders"]:
            for song in folder["songs"]:
                for chart_type in ("single", "double"):
                    for difficulty in song[f"difficulties_{chart_type}"]:
                        key = (
                            section["section_name"],
                            folder["folder_name"],
                            song["song_title"],
                            chart_type,
                            difficulty,
                        )
                        if key not in song_meters:
                            unrated_songs.append(
                                (
                                    section["section_name"],
                                    folder["folder_name"],
                                    song["song_title"],
                                    chart_type,
                                    difficulty,
                                )
                            )

    unrated_courses = []
    for classification in course_catalog:
        for pack in classification["packs"]:
            for course in pack["courses"]:
                for chart_type in ("single", "double"):
                    for difficulty in course[f"difficulties_{chart_type}"]:
                        key = (
                            classification["classification_name"],
                            pack["pack_name"],
                            course["course_name"],
                            chart_type,
                            difficulty,
                        )
                        if key not in course_meters:
                            unrated_courses.append(
                                (
                                    classification["classification_name"],
                                    pack["pack_name"],
                                    course["course_name"],
                                    chart_type,
                                    difficulty,
                                )
                            )

    lines = [
        "Charts in the leaderboard catalogs with no matching numeric meter.",
        "Charts without a recorded score are not included.",
        "",
        "Unrated song charts:",
    ]
    if unrated_songs:
        lines.extend(
            f"- {section} / {folder} / {song} | "
            f"{chart_type.title()} | {difficulty}"
            for section, folder, song, chart_type, difficulty in sorted(
                unrated_songs, key=lambda chart: tuple(value.casefold() for value in chart)
            )
        )
    else:
        lines.append("- None")

    lines.extend(("", "Unrated course charts:"))
    if unrated_courses:
        lines.extend(
            f"- {classification} / {pack} / {course} | "
            f"{chart_type.title()} | {difficulty}"
            for classification, pack, course, chart_type, difficulty in sorted(
                unrated_courses, key=lambda chart: tuple(value.casefold() for value in chart)
            )
        )
    else:
        lines.append("- None")

    return "\n".join(lines) + "\n"

def build_hardest_difficulty_by_entity(players, score_key, identity_keys, chart_type=None):
    hardest_difficulty_by_entity = {}
    for player in players:
        for score in player.get(score_key, []):
            if chart_type is not None and score.get("type") != chart_type:
                continue
            entity_key = tuple(score.get(key) for key in identity_keys)
            difficulty = normalize_difficulty_name(score.get("difficulty"))
            if difficulty in DIFFICULTY_RANK:
                current_difficulty = hardest_difficulty_by_entity.get(entity_key)
                if current_difficulty is None or DIFFICULTY_RANK[difficulty] > DIFFICULTY_RANK[current_difficulty]:
                    hardest_difficulty_by_entity[entity_key] = difficulty
    return hardest_difficulty_by_entity

def build_entity_record_statistics(
    players,
    score_key,
    grouping_key,
    grouping_names,
    identity_keys,
    chart_type,
    machine_records_only,
):
    score_totals = Counter()
    included_scores = []
    hardest_difficulty_by_entity = build_hardest_difficulty_by_entity(
        players,
        score_key,
        identity_keys,
        chart_type,
    )

    for player in players:
        player_name = player["player_name"]
        for score in player.get(score_key, []):
            if score.get("type") != chart_type:
                continue
            if machine_records_only and score.get("position") != 1:
                continue
            score_totals[player_name] += 1
            included_scores.append((player_name, score))

    minimum_scores = 10 if machine_records_only else 1
    eligible_players = {
        player_name
        for player_name, total in score_totals.items()
        if total >= minimum_scores
    }
    difficulty_counts = {difficulty: Counter() for difficulty in DIFFICULTY_ORDER}
    grouping_counts = {name: Counter() for name in grouping_names}
    most_difficult_counts = Counter()

    for player_name, score in included_scores:
        if player_name not in eligible_players:
            continue

        difficulty = normalize_difficulty_name(score.get("difficulty"))
        if difficulty in difficulty_counts:
            difficulty_counts[difficulty][player_name] += 1

        entity_key = tuple(score.get(key) for key in identity_keys)
        if (
            (not machine_records_only or score.get("position") == 1)
            and difficulty == hardest_difficulty_by_entity.get(entity_key)
        ):
            most_difficult_counts[player_name] += 1

        grouping_name = score.get(grouping_key)
        if grouping_name in grouping_counts:
            grouping_counts[grouping_name][player_name] += 1

    def build_categories(category_definitions, counts):
        categories = []
        for key, label in category_definitions:
            leaders = [
                {"player": player_name, "count": count}
                for player_name, count in sorted(
                    counts[key].items(), key=lambda item: (-item[1], item[0])
                )
            ]
            categories.append({"key": key, "label": label, "leaders": leaders})
        return categories

    grouping_categories = []
    for grouping_name in grouping_names:
        category_key = re.sub(r"[^a-z0-9]+", "-", grouping_name.lower()).strip("-")
        grouping_categories.extend(
            build_categories(
                [(category_key, grouping_name)],
                {category_key: grouping_counts[grouping_name]},
            )
        )

    difficulty_categories = build_categories(
        [(difficulty.lower(), difficulty) for difficulty in DIFFICULTY_ORDER],
        {difficulty.lower(): difficulty_counts[difficulty] for difficulty in DIFFICULTY_ORDER},
    )
    difficulty_categories.append({
        "key": "most-difficult",
        "label": "Most Difficult",
        "leaders": [
            {"player": player_name, "count": count}
            for player_name, count in sorted(
                most_difficult_counts.items(), key=lambda item: (-item[1], item[0])
            )
        ],
    })

    return {
        "qualified_players": len(eligible_players),
        "minimum_scores": minimum_scores,
        "difficulties": difficulty_categories,
        "groupings": grouping_categories,
    }

def build_record_statistics(players, folder_whitelist, course_pack_whitelist):
    return {
        entity: {
            scope: build_entity_record_statistics(
                players,
                score_key,
                grouping_key,
                grouping_names,
                identity_keys,
                chart_type,
                machine_records_only=scope == "machine_records",
            )
            for scope in ("all", "machine_records")
        }
        for entity, score_key, grouping_key, grouping_names, identity_keys, chart_type in (
            (
                "song_singles",
                "song_scores",
                "section",
                list(folder_whitelist),
                ("section", "folder", "song"),
                "single",
            ),
            (
                "song_doubles",
                "song_scores",
                "section",
                list(folder_whitelist),
                ("section", "folder", "song"),
                "double",
            ),
            (
                "course_singles",
                "course_scores",
                "classification",
                list(course_pack_whitelist),
                ("classification", "pack", "course"),
                "single",
            ),
            (
                "course_doubles",
                "course_scores",
                "classification",
                list(course_pack_whitelist),
                ("classification", "pack", "course"),
                "double",
            ),
        )
    }

def build_latest_pbs(
    players,
    song_difficulty_meters,
    course_difficulty_meters,
    limit=100,
):
    entries = []
    for player in players:
        entries.extend(
            {
                **score,
                "player": player["player_name"],
                "record_type": "Song",
                "meter": get_score_meter(
                    score,
                    song_difficulty_meters,
                    ("section", "folder", "song"),
                ),
            }
            for score in player.get("song_scores", [])
        )
        entries.extend(
            {
                **score,
                "player": player["player_name"],
                "record_type": "Course",
                "meter": get_score_meter(
                    score,
                    course_difficulty_meters,
                    ("classification", "pack", "course"),
                ),
            }
            for score in player.get("course_scores", [])
        )
    entries.sort(key=date_sort_key, reverse=True)
    machine_records = [entry for entry in entries if entry.get("position") == 1]
    return {
        "all": entries[:limit],
        "machine_records": machine_records[:limit],
    }

def date_sort_key(entry):
    played = entry.get("date")
    if not isinstance(played, str) or played == "Unknown Date":
        return (False, "")
    return (True, played)

def build_player_standings(players):
    standings = []
    for player in players:
        song_scores = player.get("song_scores", [])
        course_scores = player.get("course_scores", [])
        song_records = sum(score.get("position") == 1 for score in song_scores)
        course_records = sum(score.get("position") == 1 for score in course_scores)
        standings.append({
            **player,
            "song_top_records": song_records,
            "course_top_records": course_records,
            "total_scores": len(song_scores) + len(course_scores),
        })

    standings.sort(
        key=lambda player: (
            -(player["song_top_records"] + player["course_top_records"]),
            player["player_name"],
        )
    )
    return standings

def build_player_profiles(
    players,
    folder_whitelist,
    course_pack_whitelist,
    song_difficulty_meters,
    course_difficulty_meters,
):
    profiles = []
    player_profile_ids = {}
    hardest_song_difficulty_by_entity = build_hardest_difficulty_by_entity(
        players,
        "song_scores",
        ("section", "folder", "song"),
    )

    for player_id, player in enumerate(players):
        player_name = player["player_name"]
        song_scores = [
            {
                **score,
                "record_type": "song",
                "meter": get_score_meter(
                    score,
                    song_difficulty_meters,
                    ("section", "folder", "song"),
                ),
                "is_most_difficult": normalize_difficulty_name(score.get("difficulty")) == hardest_song_difficulty_by_entity.get(
                    (score.get("section"), score.get("folder"), score.get("song"))
                ),
            }
            for score in player.get("song_scores", [])
        ]
        course_scores = [
            {
                **score,
                "record_type": "course",
                "meter": get_score_meter(
                    score,
                    course_difficulty_meters,
                    ("classification", "pack", "course"),
                ),
            }
            for score in player.get("course_scores", [])
        ]
        def build_meter_statistics(machine_records_only):
            return {
                "song-single": build_meter_distribution(
                    song_scores,
                    song_difficulty_meters,
                    ("section", "folder", "song"),
                    "single",
                    machine_records_only,
                ),
                "song-double": build_meter_distribution(
                    song_scores,
                    song_difficulty_meters,
                    ("section", "folder", "song"),
                    "double",
                    machine_records_only,
                ),
                "course-single": build_meter_distribution(
                    course_scores,
                    course_difficulty_meters,
                    ("classification", "pack", "course"),
                    "single",
                    machine_records_only,
                ),
                "course-double": build_meter_distribution(
                    course_scores,
                    course_difficulty_meters,
                    ("classification", "pack", "course"),
                    "double",
                    machine_records_only,
                ),
            }

        meter_statistics = {
            "all_passes": build_meter_statistics(False),
            "machine_records": build_meter_statistics(True),
        }

        def build_grade_statistics(machine_records_only):
            return {
                "song-single": build_grade_distribution(
                    song_scores,
                    ("section", "folder", "song"),
                    "single",
                    machine_records_only,
                ),
                "song-double": build_grade_distribution(
                    song_scores,
                    ("section", "folder", "song"),
                    "double",
                    machine_records_only,
                ),
                "course-single": build_grade_distribution(
                    course_scores,
                    ("classification", "pack", "course"),
                    "single",
                    machine_records_only,
                ),
                "course-double": build_grade_distribution(
                    course_scores,
                    ("classification", "pack", "course"),
                    "double",
                    machine_records_only,
                ),
            }

        grade_statistics = {
            "all_passes": build_grade_statistics(False),
            "machine_records": build_grade_statistics(True),
        }

        def build_combo_statistics(machine_records_only):
            return {
                "song-single": build_combo_distribution(
                    song_scores,
                    ("section", "folder", "song"),
                    "single",
                    machine_records_only,
                ),
                "song-double": build_combo_distribution(
                    song_scores,
                    ("section", "folder", "song"),
                    "double",
                    machine_records_only,
                ),
                "course-single": build_combo_distribution(
                    course_scores,
                    ("classification", "pack", "course"),
                    "single",
                    machine_records_only,
                ),
                "course-double": build_combo_distribution(
                    course_scores,
                    ("classification", "pack", "course"),
                    "double",
                    machine_records_only,
                ),
            }

        combo_statistics = {
            "all_passes": build_combo_statistics(False),
            "machine_records": build_combo_statistics(True),
        }

        def build_combo_meter_statistics(machine_records_only):
            return {
                "song-single": build_combo_meter_distribution(
                    song_scores,
                    song_difficulty_meters,
                    ("section", "folder", "song"),
                    "single",
                    machine_records_only,
                ),
                "song-double": build_combo_meter_distribution(
                    song_scores,
                    song_difficulty_meters,
                    ("section", "folder", "song"),
                    "double",
                    machine_records_only,
                ),
                "course-single": build_combo_meter_distribution(
                    course_scores,
                    course_difficulty_meters,
                    ("classification", "pack", "course"),
                    "single",
                    machine_records_only,
                ),
                "course-double": build_combo_meter_distribution(
                    course_scores,
                    course_difficulty_meters,
                    ("classification", "pack", "course"),
                    "double",
                    machine_records_only,
                ),
            }

        combo_meter_statistics = {
            "all_passes": build_combo_meter_statistics(False),
            "machine_records": build_combo_meter_statistics(True),
        }

        def build_difficulty_counts(scores):
            counts = Counter(score.get("difficulty") for score in scores)
            ordered = [difficulty for difficulty in DIFFICULTY_ORDER if counts[difficulty]]
            ordered.extend(sorted(set(counts) - set(DIFFICULTY_ORDER)))
            return [{"label": difficulty, "count": counts[difficulty]} for difficulty in ordered]

        song_mix_counts = Counter(score.get("section") for score in song_scores)
        course_classification_counts = Counter(score.get("classification") for score in course_scores)

        player_profile_ids[player_name] = player_id
        profiles.append({
            "player_name": player_name,
            "initials": player.get("initials", []),
            "song_difficulty_counts": build_difficulty_counts(song_scores),
            "song_group_counts": [
                {"label": section, "count": song_mix_counts[section]}
                for section in folder_whitelist
            ],
            "course_difficulty_counts": build_difficulty_counts(course_scores),
            "course_group_counts": [
                {"label": classification, "count": course_classification_counts[classification]}
                for classification in course_pack_whitelist
            ],
            "song_scores": song_scores,
            "course_scores": course_scores,
            "meter_statistics": meter_statistics,
            "grade_statistics": grade_statistics,
            "combo_statistics": combo_statistics,
            "combo_meter_statistics": combo_meter_statistics,
        })

    return profiles, player_profile_ids

def generate_html_with_jinja():
    song_catalog, course_catalog, players, folder_whitelist, course_pack_whitelist = load_yaml_data()
    with open(SONG_DIFFICULTIES_PATH, "r", encoding="utf-8") as f:
        song_difficulty_catalog = yaml.safe_load(f)
    with open(COURSE_DIFFICULTIES_PATH, "r", encoding="utf-8") as f:
        course_difficulty_catalog = yaml.safe_load(f)
    song_difficulty_meters = build_song_difficulty_meters(song_difficulty_catalog)
    course_difficulty_meters = build_course_difficulty_meters(course_difficulty_catalog)
    unrated_chart_report = build_unrated_chart_report(
        song_catalog,
        course_catalog,
        song_difficulty_meters,
        course_difficulty_meters,
    )
    UNRATED_CHARTS_PATH.write_text(unrated_chart_report, encoding="utf-8")
    record_statistics = build_record_statistics(players, folder_whitelist, course_pack_whitelist)
    latest_pbs = build_latest_pbs(
        players,
        song_difficulty_meters,
        course_difficulty_meters,
    )
    player_standings = build_player_standings(players)
    player_profiles, player_profile_ids = build_player_profiles(
        players,
        folder_whitelist,
        course_pack_whitelist,
        song_difficulty_meters,
        course_difficulty_meters,
    )
    
    # Configure Jinja environments to read your templates folder
    file_loader = FileSystemLoader(SCRIPT_DIR / "Input")
    env = Environment(loader=file_loader)
    
    # Load and compile the blueprint file
    template = env.get_template("template.html")
    
    # Pass data directly down to the Jinja template rendering scope
    rendered_output = template.render(
        last_updated=datetime.now().strftime("%Y-%m-%d @ %H:%M"),
        song_catalog=song_catalog,
        course_catalog=course_catalog,
        song_difficulty_meters=song_difficulty_meters,
        course_difficulty_meters=course_difficulty_meters,
        players=player_standings,
        record_statistics=record_statistics,
        latest_pbs=latest_pbs,
        player_profiles=player_profiles,
        player_profile_ids=player_profile_ids,
        player_profile_score_limit=PLAYER_PROFILE_SCORE_LIMIT,
    )
    
    # Export completed build to disk
    OUTPUT_HTML.parent.mkdir(parents=True, exist_ok=True)
    OUTPUT_CSS.write_text(SOURCE_CSS.read_text(encoding="utf-8"), encoding="utf-8")
    with open(OUTPUT_HTML, "w", encoding="utf-8") as f:
        f.write(rendered_output)
        
    print(f"Successfully generated clean Jinja2 leaderboard view to: {OUTPUT_HTML}")

if __name__ == "__main__":
    generate_html_with_jinja()

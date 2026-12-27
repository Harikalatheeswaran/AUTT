import numpy as np
import pytest

from level_meter.levels import (
    FLOOR_DB,
    LOUD_FROM_DB,
    MEDIUM_FROM_DB,
    Reading,
    draw_bar,
    level_db,
    render_line,
    zone,
)


def tone(amplitude, samples=1600, hz=1000, rate=16000):
    return amplitude * np.sin(2 * np.pi * hz * np.arange(samples) / rate)


# ---- level_db: how loud is one block of sound? -------------------------------------------------------------


def test_digital_silence_is_the_floor():
    assert level_db(np.zeros(800)) == FLOOR_DB


def test_an_empty_block_is_the_floor():
    assert level_db(np.array([])) == FLOOR_DB


def test_a_constant_tenth_of_full_scale_is_minus_20_db():
    assert level_db(np.full(800, 0.1)) == pytest.approx(-20.0)


def test_a_full_scale_square_wave_is_0_db():
    assert level_db(np.tile([1.0, -1.0], 400)) == pytest.approx(0.0)


def test_a_full_scale_sine_is_minus_3_db_because_rms_averages_the_wave():
    assert level_db(tone(1.0)) == pytest.approx(-3.01, abs=0.05)


def test_the_sign_of_the_samples_does_not_matter():
    block = tone(0.3)
    assert level_db(-block) == pytest.approx(level_db(block))


def test_sound_below_the_floor_is_clipped_to_the_floor():
    assert level_db(np.full(100, 1e-6)) == FLOOR_DB  # that is -120 dBFS


def test_the_soundcard_shape_of_n_frames_by_1_channel_works_and_float32_is_fine():
    block = np.full((800, 1), 0.1, dtype=np.float32)
    assert level_db(block) == pytest.approx(-20.0, abs=0.01)


def test_a_block_with_nan_is_treated_as_silence_not_a_crash():
    assert level_db(np.array([np.nan, 0.5])) == FLOOR_DB


def test_a_block_with_infinity_is_treated_as_silence_not_a_crash():
    assert level_db(np.array([np.inf, 0.5])) == FLOOR_DB


# ---- zone: low, medium or loud? --------------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("db", "name"),
    [
        (-100.0, "silent"),
        (FLOOR_DB, "silent"),
        (FLOOR_DB + 0.1, "low"),
        (MEDIUM_FROM_DB - 0.1, "low"),
        (MEDIUM_FROM_DB, "medium"),
        (LOUD_FROM_DB - 0.1, "medium"),
        (LOUD_FROM_DB, "loud"),
        (0.0, "loud"),
    ],
)
def test_zone_boundaries(db, name):
    assert zone(db) == name


# ---- draw_bar: one (character, colour) per cell -------------------------------------------------------------


def styles(cells):
    return [style for _char, style in cells]


def chars(cells):
    return "".join(char for char, _style in cells)


def test_a_silent_bar_is_all_dots():
    cells = draw_bar(FLOOR_DB, FLOOR_DB, 60)
    assert chars(cells) == "." * 60
    assert set(styles(cells)) == {"dim"}


def test_half_loudness_fills_half_the_bar_and_it_is_all_green():
    cells = draw_bar(-30.0, FLOOR_DB, 60)
    assert chars(cells) == "#" * 30 + "." * 30
    assert styles(cells)[:30] == ["green"] * 30
    assert set(styles(cells)[30:]) == {"dim"}


def test_a_full_bar_is_green_then_yellow_then_red():
    cells = draw_bar(0.0, FLOOR_DB, 60)
    assert chars(cells) == "#" * 60
    assert styles(cells) == ["green"] * 36 + ["yellow"] * 15 + ["red"] * 9


def test_the_colours_belong_to_the_position_so_a_louder_sound_just_lights_more_cells():
    quiet = draw_bar(-40.0, FLOOR_DB, 60)
    loud = draw_bar(-3.0, FLOOR_DB, 60)
    lit_quiet = [style for char, style in quiet if char == "#"]
    lit_loud = [style for char, style in loud if char == "#"]
    assert lit_loud[: len(lit_quiet)] == lit_quiet
    assert lit_loud.count("red") == 6


def test_a_level_above_full_scale_or_below_the_floor_never_changes_the_width():
    assert len(draw_bar(+6.0, FLOOR_DB, 40)) == 40
    assert chars(draw_bar(+6.0, FLOOR_DB, 40)) == "#" * 40
    assert len(draw_bar(-90.0, FLOOR_DB, 40)) == 40


def test_the_peak_marker_sits_above_the_bar_in_the_colour_of_its_zone():
    cells = draw_bar(-30.0, -12.0, 60)  # peak 80 % of the way along = cell 48, a yellow cell
    assert chars(cells)[48] == "|"
    assert styles(cells)[48] == "yellow"
    assert chars(cells).count("|") == 1
    assert chars(cells)[:30] == "#" * 30


def test_a_peak_inside_the_lit_part_is_hidden():
    cells = draw_bar(-12.0, -30.0, 60)
    assert "|" not in chars(cells)


def test_a_peak_at_full_scale_stays_inside_the_bar():
    cells = draw_bar(-30.0, 0.0, 60)
    assert chars(cells)[59] == "|"
    assert len(cells) == 60


# ---- render_line: the whole single line --------------------------------------------------------------------------


@pytest.mark.parametrize("width", [40, 60, 80, 120, 200])
def test_the_line_never_reaches_the_last_column_so_it_can_never_wrap(width):
    reading = Reading(level_db=-12.3, peak_db=-6.0, max_db=-3.0, seconds=4.0, blocks=80)
    line = render_line(reading, width)
    assert line.cell_len <= width - 1
    assert "\n" not in line.plain


def test_the_line_shows_the_decibels_and_the_zone_word():
    quiet = render_line(Reading(level_db=-40.0, blocks=5), 80).plain
    middle = render_line(Reading(level_db=-20.0, blocks=5), 80).plain
    loud = render_line(Reading(level_db=-5.0, blocks=5), 80).plain
    assert "-40.0 dBFS" in quiet and "LOW" in quiet
    assert "-20.0 dBFS" in middle and "MEDIUM" in middle
    assert "-5.0 dBFS" in loud and "LOUD" in loud


def test_silence_says_silent():
    assert "SILENT" in render_line(Reading(level_db=FLOOR_DB, blocks=5), 80).plain


def test_the_word_and_the_numbers_use_the_colour_of_the_zone():
    from rich.console import Console

    console = Console(width=80, color_system="standard", force_terminal=True)
    for db, colour in [(-40.0, "green"), (-20.0, "yellow"), (-5.0, "red")]:
        line = render_line(Reading(level_db=db, blocks=5), 80)
        word_style = line.get_style_at_offset(console, len(line.plain) - 1)
        number_style = line.get_style_at_offset(console, line.plain.index("dBFS"))
        assert word_style.color.name == colour
        assert number_style.color.name == colour


def test_before_the_first_block_arrives_it_says_so_instead_of_showing_a_fake_zero():
    line = render_line(Reading(), 80).plain
    assert "opening" in line.lower()
    assert "dBFS" not in line

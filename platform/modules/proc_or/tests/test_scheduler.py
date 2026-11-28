from modules.proc_or.scheduler import Candidate, solve


def test_capacity_and_release_respected():
    cands = [Candidate(f"L{i}", True, release_day=0, j120_day=100, weight=1) for i in range(3)]
    sol = solve(cands, commission=[(5, 2), (12, 2)], board=[(20, 1), (30, 1), (40, 1)],
                lead_days=7, signature_delay=5)
    assert sol.status == "OPTIMAL"
    assert max(sol.commission_used) <= 2 and sol.board_used == [1, 1, 1]
    for s in sol.slots.values():
        assert s.board_day >= s.commission_day + 7 and not s.expired


def test_release_after_session_excludes_it():
    sol = solve([Candidate("A", True, release_day=6, j120_day=100, weight=1)],
                commission=[(5, 9), (12, 9)], board=[(15, 9), (25, 9)], lead_days=7, signature_delay=0)
    assert sol.slots["A"].commission_day == 12 and sol.slots["A"].board_day == 25


def test_lexicographic_expired_before_waiting():
    # One early board seat. A (small) expires without it; B (big) is on time either way.
    # Minimising weighted waiting alone would give the seat to B; expired-first gives it to A.
    cands = [Candidate("A", False, release_day=0, j120_day=15, weight=10),
             Candidate("B", False, release_day=0, j120_day=100, weight=50)]
    sol = solve(cands, commission=[], board=[(10, 1), (40, 1)], lead_days=0, signature_delay=5)
    assert sol.slots["A"].board_day == 10 and not sol.slots["A"].expired
    assert sol.slots["B"].board_day == 40 and sol.slots["B"].waiting == 30


def test_weight_decides_who_is_saved():
    cands = [Candidate("small", False, 0, j120_day=15, weight=1),
             Candidate("big", False, 0, j120_day=15, weight=900)]
    sol = solve(cands, commission=[], board=[(10, 1), (40, 1)], lead_days=0, signature_delay=5)
    assert not sol.slots["big"].expired and sol.slots["small"].expired


def test_no_session_in_horizon_means_expired():
    sol = solve([Candidate("A", False, release_day=50, j120_day=60, weight=3)],
                commission=[], board=[(10, 5)], lead_days=0, signature_delay=0)
    assert sol.slots["A"].expired and sol.slots["A"].flags == ["no_session_in_horizon"]


def test_empty():
    assert solve([], [(1, 1)], [(2, 1)], 0, 0).slots == {}


# ---- current practice: first come, first served (#75) ------------------------------------------
from modules.proc_or.scheduler import first_come  # noqa: E402


def test_first_come_takes_lots_in_release_order_and_respects_capacity():
    cands = [Candidate("late", True, release_day=3, j120_day=100, weight=1),
             Candidate("early", True, release_day=0, j120_day=100, weight=1),
             Candidate("early2", True, release_day=0, j120_day=100, weight=1)]
    sol = first_come(cands, commission=[(5, 2), (12, 2)], board=[(20, 1), (30, 2)], lead_days=7, signature_delay=5)
    assert sol.status == "FIRST_COME"
    assert (sol.slots["early"].commission_day, sol.slots["early"].board_day) == (5, 20)
    assert (sol.slots["early2"].commission_day, sol.slots["early2"].board_day) == (5, 30)   # board 20 full
    assert sol.slots["late"].commission_day == 12 and sol.slots["late"].board_day == 30
    assert sol.commission_used == [2, 1] and sol.board_used == [1, 2]
    assert sol.slots["early2"].waiting == 10                         # same measure as solve: 30 - earliest 20


def test_first_come_does_not_hold_a_late_lot_back_where_the_optimiser_does():
    # One early board seat. B is ready first and takes it; A then misses its J120. CP-SAT gives the seat to A.
    cands = [Candidate("B", False, release_day=0, j120_day=100, weight=50),
             Candidate("A", False, release_day=1, j120_day=15, weight=10)]
    now = first_come(cands, commission=[], board=[(10, 1), (40, 1)], lead_days=0, signature_delay=5)
    opt = solve(cands, commission=[], board=[(10, 1), (40, 1)], lead_days=0, signature_delay=5)
    assert now.slots["B"].board_day == 10 and now.slots["A"].board_day == 40 and now.slots["A"].expired
    assert not opt.slots["A"].expired


def test_first_come_without_room_is_expired_and_frees_nothing():
    cands = [Candidate("A", True, 0, j120_day=100, weight=1), Candidate("B", True, 0, j120_day=100, weight=1)]
    sol = first_come(cands, commission=[(5, 2)], board=[(20, 1)], lead_days=7, signature_delay=0)
    assert sol.slots["A"].board_day == 20
    assert sol.slots["B"].expired and sol.slots["B"].flags == ["no_session_in_horizon"]
    assert sol.commission_used == [1]                                  # B did not keep a commission seat


def test_first_come_empty():
    assert first_come([], [(1, 1)], [(2, 1)], 0, 0).slots == {}

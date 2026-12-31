class Runner:
    def __init__(self, name: str, team: str, seconds: int):
        self.name = name
        self.team = team
        self.seconds = seconds


def median_time(xs: list[int]) -> float:
    ordered = sorted(xs)
    n = len(ordered)
    if n % 2 == 1:
        return float(ordered[n // 2])
    return (ordered[n // 2 - 1] + ordered[n // 2]) / 2.0


def main() -> None:
    runners = [
        Runner("ava", "blue", 312),
        Runner("ben", "red", 295),
        Runner("cam", "blue", 312),
        Runner("dan", "green", 280),
        Runner("eli", "red", 304),
        Runner("fay", "green", 295),
    ]
    by_time = sorted(runners, key=lambda r: (r.seconds, r.name))
    for i, r in enumerate(by_time):
        print(i + 1, r.name, r.team, r.seconds)

    times = [r.seconds for r in runners]
    times.sort(reverse=True)
    print("desc", times)
    print("median", f"{median_time(times):.1f}")

    teams: dict[str, int] = {}
    for r in runners:
        teams[r.team] = teams.get(r.team, 0) + r.seconds
    ranked_teams = sorted(teams.keys(), key=lambda t: teams[t])
    for t in ranked_teams:
        print("team", t, teams[t])

    names = [r.name for r in runners]
    by_rev_name = sorted(names, reverse=True)
    print("rev", ",".join(by_rev_name))


main()

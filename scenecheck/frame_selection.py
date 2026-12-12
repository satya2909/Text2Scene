"""Choose a bounded set of timeline frames for inspection."""


def select_frames(start: int, end: int, keyframes: list[int], limit: int) -> list[int]:
    """Prioritize endpoints and keyframes, then fill the largest gaps."""
    if type(limit) is not int or limit > 32:
        raise ValueError("frame_limit must be an integer no greater than 32")
    if end < start or limit <= 0:
        return []
    if limit == 1 or start == end:
        return [start]

    candidates = sorted({start, end, *(frame for frame in keyframes if start <= frame <= end)})
    if len(candidates) >= limit:
        last = len(candidates) - 1
        return [candidates[round(index * last / (limit - 1))] for index in range(limit)]

    frames = candidates
    while len(frames) < limit:
        gap_index = max(range(len(frames) - 1), key=lambda index: frames[index + 1] - frames[index])
        left, right = frames[gap_index:gap_index + 2]
        if right - left < 2:
            break
        frames.insert(gap_index + 1, (left + right) // 2)
    return frames

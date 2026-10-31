def count_failed_logins(lines, user):
    count = 0
    for line in lines:
        if "FAILED" in line:
            count += 1
    return count

import secrets
from collections.abc import Iterable

from django.contrib.auth.hashers import check_password, make_password
from django.db import transaction
from django.utils import timezone

from .models import RecoveryCode, SecurityQuestionAnswer

RECOVERY_CODE_COUNT = 10
RECOVERY_CODE_LENGTH = 12
CURATED_SECURITY_QUESTIONS = {
    "first_pet": "What was the name of your first pet?",
    "birth_city": "In what city were you born?",
    "childhood_street": "What street did you live on as a child?",
    "favorite_teacher": "What was the last name of your favorite teacher?",
    "favorite_book": "What was the title of your favorite childhood book?",
}


def normalize_answer(answer):
    return " ".join(answer.strip().casefold().split())


def issue_recovery_codes(user, count=RECOVERY_CODE_COUNT):
    raw_codes = [secrets.token_urlsafe(RECOVERY_CODE_LENGTH) for _ in range(count)]
    with transaction.atomic():
        RecoveryCode.objects.filter(user=user).delete()
        RecoveryCode.objects.bulk_create(
            [RecoveryCode(user=user, code_hash=make_password(code)) for code in raw_codes]
        )
    return raw_codes


def consume_recovery_code(user, submitted_code):
    if not submitted_code:
        return False
    with transaction.atomic():
        for code in RecoveryCode.objects.select_for_update().filter(user=user, used_at__isnull=True):
            if check_password(submitted_code.strip(), code.code_hash):
                code.used_at = timezone.now()
                code.save(update_fields=["used_at"])
                return True
    return False


def save_security_answers(user, answers: Iterable[tuple[str, str]]):
    answer_rows = list(answers)
    if len(answer_rows) != 3 or len({key for key, _ in answer_rows}) != 3:
        raise ValueError("Exactly three different security questions are required.")
    if any(key not in CURATED_SECURITY_QUESTIONS for key, _ in answer_rows):
        raise ValueError("Choose questions from the curated list.")
    if any(not normalize_answer(answer) for _, answer in answer_rows):
        raise ValueError("Security question answers cannot be blank.")
    with transaction.atomic():
        SecurityQuestionAnswer.objects.filter(user=user).delete()
        SecurityQuestionAnswer.objects.bulk_create(
            [
                SecurityQuestionAnswer(
                    user=user,
                    question_key=key,
                    answer_hash=make_password(normalize_answer(answer)),
                )
                for key, answer in answer_rows
            ]
        )


def verify_security_answers(user, answers):
    matched = 0
    configured = list(SecurityQuestionAnswer.objects.filter(user=user))
    for saved in configured:
        answer = normalize_answer(answers.get(saved.question_key, ""))
        if answer and check_password(answer, saved.answer_hash):
            matched += 1
    return len(configured) == 3 and matched >= 2

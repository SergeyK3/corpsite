"""Publish the initial concurrent-duty application using the normal template lifecycle.

Run after concurrentapp001 on TEST, with an authorized template editor's user ID.
The transfer template supplies the current header and signature in both languages.
"""
from __future__ import annotations

import argparse

from app.services.personnel_application_template_service import (
    CONCURRENT_TYPE_CODE, TRANSFER_TYPE_CODE, get_published_template,
    get_template, publish_draft, save_draft,
)

BODY_RU = (
    "Прошу разрешить мне с {{concurrent_start_date}} совмещение по должности «{{concurrent_position}}» "
    "в подразделении «{{concurrent_org_unit}}» на {{additional_rate}} ставки. "
    "Общая ставка с учётом совмещения — {{total_rate}}."
)
BODY_KK = (
    "{{concurrent_start_date}} бастап «{{concurrent_org_unit}}» бөлімшесінде "
    "«{{concurrent_position}}» лауазымын {{additional_rate}} мөлшерлеме көлемінде "
    "қоса атқаруға рұқсат беруіңізді сұраймын. Қоса атқаруды ескергендегі жалпы "
    "мөлшерлеме — {{total_rate}}."
)


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--actor-user-id", type=int, required=True)
    args = parser.parse_args()
    if args.actor_user_id < 1:
        parser.error("actor-user-id must be positive")
    source = get_published_template(TRANSFER_TYPE_CODE)
    if source is None:
        raise SystemExit("Published TRANSFER.REQUEST template is required")
    state = get_template(CONCURRENT_TYPE_CODE)
    if state["published"]:
        raise SystemExit("Concurrent template is already published; manual review required")
    if state["draft"]:
        raise SystemExit("Concurrent template already has a draft; manual review required")
    values = {key: source[key] for key in (
        "header_ru", "header_kk", "signature_ru", "signature_kk",
    )}
    values.update(title_ru="Заявление о совмещении", title_kk="Қоса атқару туралы өтініш",
                  body_ru=BODY_RU, body_kk=BODY_KK)
    draft = save_draft(CONCURRENT_TYPE_CODE, values, args.actor_user_id,
        expected_version_id=None, expected_revision=None, expected_published_version_id=None)
    published = publish_draft(CONCURRENT_TYPE_CODE, draft["version_id"], draft["revision"], args.actor_user_id)
    print(f"template_version={published['version_number']} version_id={published['version_id']}")


if __name__ == "__main__":
    main()

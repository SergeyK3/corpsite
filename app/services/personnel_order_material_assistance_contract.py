"""Material assistance draft contract. The sum belongs to the order, never the application."""
TYPE = "MATERIAL_ASSISTANCE"
VARIABLES = (
    "position.dative_ru", "org_unit.genitive_ru", "employee.full_name_dative_ru",
    "org_unit.document_genitive_kk", "position.document_possessive_kk",
    "employee.full_name_dative_kk", "material.amount_tenge",
    "basis.application_reference_ru", "basis.application_reference_kk",
)
REQUIRED = {
    "body_template_ru": ("position.dative_ru", "org_unit.genitive_ru", "employee.full_name_dative_ru", "material.amount_tenge"),
    "body_template_kk": ("org_unit.document_genitive_kk", "position.document_possessive_kk", "employee.full_name_dative_kk", "material.amount_tenge"),
    "basis_template_ru": ("basis.application_reference_ru",),
    "basis_template_kk": ("basis.application_reference_kk",),
}
TEXTS = {
    "title_ru": "О материальной помощи", "title_kk": "Материалдық көмек туралы",
    "preamble_ru": "На основании личного заявления работника",
    "preamble_kk": "Қызметкердің жеке өтініші негізінде",
    "body_template_ru": "Оказать материальную помощь {{position.dative_ru}} {{org_unit.genitive_ru}} {{employee.full_name_dative_ru}} в размере {{material.amount_tenge}} тенге.",
    "body_template_kk": "{{org_unit.document_genitive_kk}} {{position.document_possessive_kk}} {{employee.full_name_dative_kk}} {{material.amount_tenge}} теңге мөлшерінде материалдық көмек көрсетілсін.",
    "basis_template_ru": "Основание: {{basis.application_reference_ru}}.",
    "basis_template_kk": "Негіз: {{basis.application_reference_kk}}.",
}
PROJECTION = dict(title_ru=TEXTS["title_ru"], title_kk=TEXTS["title_kk"], source="BUILT_IN",
    support_level="PARTIAL", supported_locales=["ru", "kk"], uses_specialized_generator=False,
    is_pilot=False, editor_available=True,
    required_fields=["Сотрудник и формы ФИО RU/KK", "Должность и подразделение RU/KK", "Сумма в тенге", "Дата и номер заявления"],
    notes="Сумма и реквизиты заявления указываются при ручном создании приказа. Можно выбрать согласованное заявление из системы; его номер и дата подставятся автоматически.",
    pilot_detail=None, template_detail=None)
PREVIEW = {locale: {key: "[[" + key + "]]" for key in VARIABLES} for locale in ("ru", "kk")}

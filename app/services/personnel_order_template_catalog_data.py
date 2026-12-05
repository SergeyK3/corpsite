from __future__ import annotations
from app.services.personnel_order_childcare_contract import TEXTS as CHILDCARE_TEXTS, REQUIRED_FIELDS as CHILDCARE_REQUIRED_FIELDS

CATALOG_PROJECTIONS = {'HIRE': {'title_ru': 'О приёме на работу',
          'title_kk': 'Жұмысқа қабылдау туралы',
          'source': 'BUILT_IN',
          'support_level': 'SUPPORTED',
          'supported_locales': ['ru', 'kk'],
          'uses_specialized_generator': True,
          'is_pilot': False,
          'editor_available': True,
          'required_fields': [],
          'notes': 'Обязательные поля шаблона пока не формализованы; каталог не выводит данные конкретных приказов.',
          'pilot_detail': None,
          'template_detail': None},
 'TRANSFER': {'title_ru': 'О переводе',
              'title_kk': 'Ауыстыру туралы',
              'source': 'BUILT_IN',
              'support_level': 'SUPPORTED',
              'supported_locales': ['ru', 'kk'],
              'uses_specialized_generator': True,
              'is_pilot': False,
              'editor_available': True,
              'required_fields': [],
              'notes': 'Обязательные поля шаблона пока не формализованы; каталог не выводит данные конкретных '
                       'приказов.',
              'pilot_detail': None,
              'template_detail': None},
 'TERMINATION': {'title_ru': 'Об увольнении',
                 'title_kk': 'Еңбек шартын бұзу туралы',
                 'source': 'BUILT_IN',
                 'support_level': 'SUPPORTED',
                 'supported_locales': ['ru', 'kk'],
                 'uses_specialized_generator': True,
                 'is_pilot': False,
                 'editor_available': True,
                 'required_fields': ['ФИО сотрудника',
                                     'Текущая должность на русском языке',
                                     'Текущая должность на казахском языке',
                                     'Текущее подразделение на русском языке',
                                     'Текущее подразделение на казахском языке',
                                     'Дата увольнения',
                                     'Причина увольнения',
                                     'Количество дней неиспользованного отпуска',
                                     'Основание'],
                 'notes': 'Обязательные поля шаблона пока не формализованы; каталог не выводит данные конкретных '
                          'приказов.',
                 'pilot_detail': None,
                 'template_detail': {'required_fields': ['ФИО сотрудника',
                                                         'Текущая должность на русском языке',
                                                         'Текущая должность на казахском языке',
                                                         'Текущее подразделение на русском языке',
                                                         'Текущее подразделение на казахском языке',
                                                         'Дата увольнения',
                                                         'Причина увольнения',
                                                         'Количество дней неиспользованного отпуска',
                                                         'Основание'],
                                     'additional_fields': [],
                                     'document_parts': ['Заголовок',
                                                        'Преамбула',
                                                        'ПРИКАЗЫВАЮ: / БҰЙЫРАМЫН:',
                                                        'Распорядительный текст',
                                                        'Основание',
                                                        'Печатный подвал'],
                                     'variables': [{'code': 'employee.full_name', 'label': 'ФИО сотрудника'},
                                                   {'code': 'position.title_ru',
                                                    'label': 'Текущая должность на русском языке'},
                                                   {'code': 'position.title_kk',
                                                    'label': 'Текущая должность на казахском языке'},
                                                   {'code': 'org_unit.title_ru',
                                                    'label': 'Текущее подразделение на русском языке'},
                                                   {'code': 'org_unit.title_kk',
                                                    'label': 'Текущее подразделение на казахском языке'},
                                                   {'code': 'effective_date', 'label': 'Дата увольнения'},
                                                   {'code': 'effective_date_local', 'label': 'Дата увольнения (ДД.ММ.ГГГГ)'},
                                                   {'code': 'termination.reason', 'label': 'Причина увольнения'},
                                                   {'code': 'termination.unused_leave_days',
                                                    'label': 'Количество дней неиспользованного отпуска'},
                                                   {'code': 'basis', 'label': 'Основание'}],
                                     'specialty_note': 'Текущие должность и подразделение берутся из документного '
                                                       'снимка назначения; ставка в текст не включается.',
                                     'previews': {'ru': {'title': 'Об увольнении',
                                                         'preamble': 'В соответствии с Трудовым кодексом Республики '
                                                                     'Казахстан',
                                                         'directive': 'ПРИКАЗЫВАЮ:',
                                                         'body': 'Уволить [[ФИО сотрудника]], [[Должность]] '
                                                                 'подразделения «[[Подразделение]]», [[Дата '
                                                                 'увольнения]]. Причина увольнения: [[Причина '
                                                                 'увольнения]]. Бухгалтерии произвести расчёт за '
                                                                 '[[Количество дней неиспользованного отпуска]] '
                                                                 'календарных дней неиспользованного трудового '
                                                                 'отпуска.',
                                                         'basis': 'Основание: [[Основание]]',
                                                         'footer': 'С приказом ознакомлен(а): ___________________ '
                                                                   '[Фамилия И.]\n'
                                                                   '«___» ______________ 20___ г.\n'
                                                                   'Исполнитель: [Инициалы и фамилия исполнителя]'},
                                                  'kk': {'title': 'Еңбек шартын бұзу туралы',
                                                         'preamble': 'Қазақстан Республикасының Еңбек кодексіне сәйкес',
                                                         'directive': 'БҰЙЫРАМЫН:',
                                                         'body': '[[Бөлімше]] бөлімшесінің [[Лауазым]] қызметкері '
                                                                 '[[Қызметкердің аты-жөні]] еңбек шарты [[Жұмыстан '
                                                                 'босату күні]] бастап бұзылсын. Себебі: [[Жұмыстан '
                                                                 'босату себебі]]. Бухгалтерлік есеп бөлімі '
                                                                 'пайдаланылмаған еңбек демалысының [[Пайдаланылмаған '
                                                                 'демалыс күндерінің саны]] күнтізбелік күніне есеп '
                                                                 'айырысу жүргізсін.',
                                                         'basis': 'Негіз: [[Негіз]]',
                                                         'footer': 'Бұйрықпен таныстым: ___________________ [Тегі А.]\n'
                                                                   '«___» ______________ 20___ ж.\n'
                                                                   'Орындаушы: [Орындаушының аты-жөні]'}}}},
 'CONCURRENT_DUTY_START': {'title_ru': 'О совмещении',
                           'title_kk': 'Қоса атқару туралы',
                           'source': 'BUILT_IN',
                           'support_level': 'SUPPORTED',
                           'supported_locales': ['ru', 'kk'],
                           'uses_specialized_generator': True,
                           'is_pilot': False,
                           'editor_available': True,
                           'required_fields': [],
                           'notes': 'Обязательные поля шаблона пока не формализованы; каталог не выводит данные '
                                    'конкретных приказов.',
                           'pilot_detail': None,
                           'template_detail': None},
 'CONCURRENT_DUTY_END': {'title_ru': 'О прекращении совмещения',
                         'title_kk': 'Ставканы алып тастау туралы',
                         'source': 'BUILT_IN',
                         'support_level': 'SUPPORTED',
                         'supported_locales': ['ru', 'kk'],
                         'uses_specialized_generator': True,
                         'is_pilot': False,
                         'editor_available': True,
                         'required_fields': [],
                         'notes': 'Обязательные поля шаблона пока не формализованы; каталог не выводит данные '
                                  'конкретных приказов.',
                         'pilot_detail': None,
                         'template_detail': None},
 'LEAVE.ANNUAL.GRANT': {'title_ru': 'О трудовом отпуске',
                        'title_kk': 'Еңбек демалысы туралы',
                        'source': 'BUILT_IN',
                        'support_level': 'SUPPORTED',
                        'supported_locales': ['ru', 'kk'],
                        'uses_specialized_generator': True,
                        'is_pilot': False,
                        'editor_available': True,
                        'required_fields': [],
                        'notes': 'Обязательные поля шаблона пока не формализованы; каталог не выводит данные '
                                 'конкретных приказов.',
                        'pilot_detail': None,
                        'template_detail': None},
 'LEAVE.UNPAID.GRANT': {'title_ru': 'Об отпуске без содержания',
                        'title_kk': 'Жалақы сақталмайтын демалыс беру туралы',
                        'source': 'BUILT_IN',
                        'support_level': 'SUPPORTED',
                        'supported_locales': ['ru', 'kk'],
                        'uses_specialized_generator': True,
                        'is_pilot': False,
                        'editor_available': True,
                        'required_fields': ['ФИО сотрудника',
                                            'Должность на русском языке',
                                            'Должность на казахском языке',
                                            'Подразделение на русском языке',
                                            'Подразделение на казахском языке',
                                            'Дата начала отпуска',
                                            'Дата окончания отпуска',
                                            'Вычисляемое количество календарных дней',
                                            'Личное заявление'],
                        'notes': 'Основание берётся из нормализованной записи; устаревшие реквизиты используются '
                                 'только как fallback, когда такой записи нет.',
                        'pilot_detail': None,
                        'template_detail': {'required_fields': ['ФИО сотрудника',
                                                                'Должность на русском языке',
                                                                'Должность на казахском языке',
                                                                'Подразделение на русском языке',
                                                                'Подразделение на казахском языке',
                                                                'Дата начала отпуска',
                                                                'Дата окончания отпуска',
                                                                'Вычисляемое количество календарных дней',
                                                                'Личное заявление'],
                                            'additional_fields': ['Дата заявления (если известна)',
                                                                  'Номер заявления (если известен)'],
                                            'document_parts': [],
                                            'variables': [{'code': 'employee.full_name', 'label': 'ФИО сотрудника'},
                                                          {'code': 'position.title_ru',
                                                           'label': 'Должность на русском языке'},
                                                          {'code': 'position.title_kk',
                                                           'label': 'Должность на казахском языке'},
                                                          {'code': 'org_unit.title_ru',
                                                           'label': 'Подразделение на русском языке'},
                                                          {'code': 'org_unit.title_kk',
                                                           'label': 'Подразделение на казахском языке'},
                                                          {'code': 'leave.start_ru',
                                                           'label': 'Дата начала отпуска на русском языке'},
                                                          {'code': 'leave.start_kk',
                                                           'label': 'Дата начала отпуска на казахском языке'},
                                                          {'code': 'leave.end_ru',
                                                           'label': 'Дата окончания отпуска на русском языке'},
                                                          {'code': 'leave.end_kk',
                                                           'label': 'Дата окончания отпуска на казахском языке'},
                                                          {'code': 'leave.days',
                                                           'label': 'Количество календарных дней'},
                                                          {'code': 'basis.application_date_ru',
                                                           'label': 'Дата личного заявления на русском языке'},
                                                          {'code': 'basis.application_date_kk',
                                                           'label': 'Дата личного заявления на казахском языке'},
                                                          {'code': 'basis.application_number_suffix',
                                                           'label': 'Номер личного заявления'}],
                                            'specialty_note': 'Ставка, специальность, сведения о ребёнке и рабочий '
                                                              'период ежегодного отпуска в этот шаблон не включаются.',
                                            'previews': {'ru': {'title': 'О предоставлении отпуска без сохранения '
                                                                         'заработной платы',
                                                                'preamble': 'В соответствии с Трудовым кодексом '
                                                                            'Республики Казахстан',
                                                                'directive': 'ПРИКАЗЫВАЮ:',
                                                                'body': 'Предоставить [[ФИО сотрудника]], '
                                                                        '[[Должность]] подразделения '
                                                                        '«[[Подразделение]]», отпуск без сохранения '
                                                                        'заработной платы с [[Дата начала отпуска]] по '
                                                                        '[[Дата окончания отпуска]] включительно '
                                                                        'продолжительностью [[Количество дней]] '
                                                                        'календарных дней.',
                                                                'basis': 'Основание: личное заявление от [[Дата '
                                                                         'заявления]] № [[Номер заявления]].',
                                                                'footer': 'С приказом ознакомлен(а): '
                                                                          '___________________ [Фамилия И.]\n'
                                                                          '«___» ______________ 20___ г.\n'
                                                                          'Исполнитель: [Инициалы и фамилия '
                                                                          'исполнителя]'},
                                                         'kk': {'title': 'Жалақы сақталмайтын демалыс беру туралы',
                                                                'preamble': 'Қазақстан Республикасының Еңбек кодексіне '
                                                                            'сәйкес',
                                                                'directive': 'БҰЙЫРАМЫН:',
                                                                'body': '[[Қызметкердің аты-жөні]], «[[Бөлімше]]» '
                                                                        'бөлімшесінің «[[Лауазым]]» қызметкеріне '
                                                                        '[[Демалыстың басталу күні]] мен [[Демалыстың '
                                                                        'аяқталу күні]] аралығындағы [[Күн саны]] '
                                                                        'күнтізбелік күнге жалақы сақталмайтын демалыс '
                                                                        'берілсін.',
                                                                'basis': 'Негіз: [[Өтініш күні]] күнгі жеке өтініш № '
                                                                         '[[Өтініш нөмірі]].',
                                                                'footer': 'Бұйрықпен таныстым: ___________________ '
                                                                          '[Тегі А.]\n'
                                                                          '«___» ______________ 20___ ж.\n'
                                                                          'Орындаушы: [Орындаушының аты-жөні]'}}}},
 'LEAVE.CHILDCARE.GRANT': {'title_ru': CHILDCARE_TEXTS['title_ru'], 'title_kk': CHILDCARE_TEXTS['title_kk'],
                         'source': 'BUILT_IN', 'support_level': 'SUPPORTED', 'supported_locales': ['ru', 'kk'],
                         'uses_specialized_generator': True, 'is_pilot': False, 'editor_available': True,
                         'required_fields': list(CHILDCARE_REQUIRED_FIELDS),
                         'notes': 'Два основания: личное заявление и свидетельство о рождении. Дата выдачи свидетельства не определяет период отпуска. Номер заявления необязателен.',
                         'pilot_detail': None, 'template_detail': None},
 'SUPPLEMENTARY_PAY': {'title_ru': 'О дополнительной оплате',
                       'title_kk': 'Қосымша ақы туралы',
                       'source': 'BUILT_IN',
                       'support_level': 'SUPPORTED',
                       'supported_locales': ['ru', 'kk'],
                       'uses_specialized_generator': True,
                       'is_pilot': False,
                       'editor_available': True,
                       'required_fields': ['Получатель доплаты', 'Должность и подразделение получателя RU/KK', 'Дата начала', 'Доплата +25% или +50%', 'Основания RU/KK'],
                       'notes': 'Доплата за расширение зоны обслуживания от собственного должностного оклада получателя.',
                       'pilot_detail': None,
                       'template_detail': None},
 'RETURN_FROM_CHILDCARE_LEAVE': {'title_ru': 'О выходе на работу из отпуска по уходу за ребёнком',
                                 'title_kk': 'Бала күтіміне байланысты демалыстан жұмысқа шығу туралы',
                                 'source': 'BUILT_IN',
                                 'support_level': 'SUPPORTED',
                                 'supported_locales': ['ru', 'kk'],
                                 'uses_specialized_generator': True,
                                 'is_pilot': True,
                                 'editor_available': True,
                                 'required_fields': ['ФИО сотрудника',
                                                     'Должность на русском языке',
                                                     'Должность на казахском языке',
                                                     'Подразделение на русском языке',
                                                     'Подразделение на казахском языке',
                                                     'Ставка',
                                                     'Дата выхода на работу',
                                                     'Основание: личное заявление или другое подтверждённое основание'],
                                 'notes': 'Обязательные поля шаблона пока не формализованы; каталог не выводит данные '
                                          'конкретных приказов.',
                                 'pilot_detail': {'required_fields': ['ФИО сотрудника',
                                                                      'Должность на русском языке',
                                                                      'Должность на казахском языке',
                                                                      'Подразделение на русском языке',
                                                                      'Подразделение на казахском языке',
                                                                      'Ставка',
                                                                      'Дата выхода на работу',
                                                                      'Основание: личное заявление или другое '
                                                                      'подтверждённое основание'],
                                                  'additional_fields': [],
                                                  'document_parts': ['Заголовок',
                                                                     'Преамбула',
                                                                     'ПРИКАЗЫВАЮ: / БҰЙЫРАМЫН:',
                                                                     'Распорядительный текст',
                                                                     'Основание',
                                                                     'Печатный подвал'],
                                                  'variables': [{'code': 'employee.full_name',
                                                                 'label': 'ФИО сотрудника'},
                                                                {'code': 'position.title_ru',
                                                                 'label': 'Должность на русском языке'},
                                                                {'code': 'position.title_kk',
                                                                 'label': 'Должность на казахском языке'},
                                                                {'code': 'org_unit.title_ru',
                                                                 'label': 'Подразделение на русском языке'},
                                                                {'code': 'org_unit.title_kk',
                                                                 'label': 'Подразделение на казахском языке'},
                                                                {'code': 'rate', 'label': 'Ставка'},
                                                                {'code': 'effective_date',
                                                                 'label': 'Дата выхода на работу'},
                                                                {'code': 'basis', 'label': 'Подтверждённое основание'}],
                                                  'specialty_note': 'Специальность хранится отдельно и в тело этого '
                                                                    'приказа не включается.',
                                                  'previews': {'ru': {'title': 'О выходе на работу из отпуска по уходу '
                                                                               'за ребёнком',
                                                                      'preamble': 'В соответствии с Трудовым кодексом '
                                                                                  'Республики Казахстан',
                                                                      'directive': 'ПРИКАЗЫВАЮ:',
                                                                      'body': 'Разрешить сотруднику [[ФИО сотрудника]] '
                                                                              'приступить к работе в связи с выходом '
                                                                              'из отпуска по уходу за ребёнком в '
                                                                              'должности [[должность]] '
                                                                              '[[Подразделение]] на [[Ставка]] ставки '
                                                                              'с [[Дата выхода]].',
                                                                      'basis': 'Основание: Личное заявление.',
                                                                      'footer': 'С приказом ознакомлен(а): '
                                                                                '___________________ [Фамилия И.]\n'
                                                                                '«___» ______________ 20___ г.\n'
                                                                                'Исполнитель: [Инициалы и фамилия '
                                                                                'исполнителя]'},
                                                               'kk': {'title': 'Бала күтіміне байланысты демалыстан '
                                                                               'жұмысқа шығу туралы',
                                                                      'preamble': 'Қазақстан Республикасының Еңбек '
                                                                                  'кодексіне сәйкес',
                                                                      'directive': 'БҰЙЫРАМЫН:',
                                                                      'body': '[[Жұмысқа шығу күні]] бастап '
                                                                              '[[Бөлімше]]ның [[Лауазым]] '
                                                                              '[[Қызметкердің аты-жөні]]ға '
                                                                              '[[Мөлшерлеме]] мөлшерлемемен бала '
                                                                              'күтіміне байланысты демалыстан жұмысқа '
                                                                              'шығуға рұқсат берілсін.',
                                                                      'basis': 'Негіз: Жеке өтініші.',
                                                                      'footer': 'Бұйрықпен таныстым: '
                                                                                '___________________ [Тегі А.]\n'
                                                                                '«___» ______________ 20___ ж.\n'
                                                                                'Орындаушы: [Орындаушының аты-жөні]'}}},
                                 'template_detail': None}}

from app.services.personnel_order_recall_contract import TEXTS as RECALL_TEXTS
CATALOG_PROJECTIONS['LEAVE.ANNUAL.RECALL'] = {
    'title_ru': RECALL_TEXTS['title_ru'], 'title_kk': RECALL_TEXTS['title_kk'],
    'source': 'BUILT_IN', 'support_level': 'DRAFT_ONLY', 'supported_locales': ['ru', 'kk'],
    'uses_specialized_generator': True, 'is_pilot': False, 'editor_available': True,
    'required_fields': ['ФИО', 'Должность RU/KZ', 'Подразделение RU/KZ', 'Дата отзыва', 'Основания RU/KZ'],
    'notes': 'Текст черновика и применение шаблона. Пересчёт отпуска и кадровые события не поддерживаются.',
    'pilot_detail': None, 'template_detail': None,
}

from app.services.personnel_order_category_contract import TYPE as CATEGORY_TYPE, TEXTS as CATEGORY_TEXTS
from app.services.personnel_order_education_template_contract import TYPE as EDUCATION_TYPE, TEXTS as EDUCATION_TEXTS, NOTES as EDUCATION_NOTES, REQUIRED_FIELDS as EDUCATION_FIELDS
CATALOG_PROJECTIONS[EDUCATION_TYPE] = dict(
    title_ru=EDUCATION_TEXTS['title_ru'], title_kk=EDUCATION_TEXTS['title_kk'], source='BUILT_IN',
    support_level='SUPPORTED', supported_locales=['ru', 'kk'], uses_specialized_generator=False,
    is_pilot=False, editor_available=True, required_fields=list(EDUCATION_FIELDS), notes=EDUCATION_NOTES,
    pilot_detail=None, template_detail=None)
from app.services.personnel_order_service_length_contract import TYPE as SERVICE_LENGTH_TYPE, TEXTS as SERVICE_LENGTH_TEXTS, REQUIRED_FIELDS as SERVICE_LENGTH_FIELDS, NOTES as SERVICE_LENGTH_NOTES
CATALOG_PROJECTIONS[SERVICE_LENGTH_TYPE] = dict(
    title_ru=SERVICE_LENGTH_TEXTS['title_ru'], title_kk=SERVICE_LENGTH_TEXTS['title_kk'], source='BUILT_IN',
    support_level='SUPPORTED', supported_locales=['ru', 'kk'], uses_specialized_generator=False,
    is_pilot=False, editor_available=True, required_fields=list(SERVICE_LENGTH_FIELDS),
    notes=SERVICE_LENGTH_NOTES,
    pilot_detail=None, template_detail=None)
from app.services.personnel_order_category_classifier_contract import REQUIRED_ORDER_FIELDS, ORDER_NOTES
from app.services.personnel_order_personal_data_contract import TYPE as PERSONAL_DATA_TYPE, TEXTS as PERSONAL_DATA_TEXTS, REQUIRED_FIELDS as PERSONAL_DATA_FIELDS, NOTES as PERSONAL_DATA_NOTES
from app.services.personnel_order_material_assistance_contract import TYPE as MATERIAL_ASSISTANCE_TYPE, PROJECTION as MATERIAL_ASSISTANCE_PROJECTION
CATALOG_PROJECTIONS[MATERIAL_ASSISTANCE_TYPE] = MATERIAL_ASSISTANCE_PROJECTION

CATALOG_PROJECTIONS[PERSONAL_DATA_TYPE] = dict(
    title_ru=PERSONAL_DATA_TEXTS['title_ru'], title_kk=PERSONAL_DATA_TEXTS['title_kk'], source='BUILT_IN',
    support_level='SUPPORTED', supported_locales=['ru', 'kk'], uses_specialized_generator=False,
    is_pilot=False, editor_available=True, required_fields=list(PERSONAL_DATA_FIELDS), notes=PERSONAL_DATA_NOTES,
    pilot_detail=None, template_detail=None)
CATALOG_PROJECTIONS[CATEGORY_TYPE] = dict(
    title_ru=CATEGORY_TEXTS['title_ru'], title_kk=CATEGORY_TEXTS['title_kk'], source='BUILT_IN',
    support_level='PARTIAL', supported_locales=['ru','kk'], uses_specialized_generator=False,
    is_pilot=False, editor_available=True, required_fields=list(REQUIRED_ORDER_FIELDS),
    notes=ORDER_NOTES,
    pilot_detail=None, template_detail=None)

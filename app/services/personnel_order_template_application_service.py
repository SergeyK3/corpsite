"""Published templates applied atomically to all active item-level blocks."""
from __future__ import annotations
import json, re
from datetime import date
from app.services.personnel_order_print_titles import printable_template, template_text_snapshot, rendered_order_snapshot
from typing import Any, Mapping
from sqlalchemy import text
from app.db.engine import engine
from app.services.personnel_order_template_validation import validate_template_texts
from app.services.personnel_order_rate_format import format_template_rate
from app.services.personnel_orders_editorial.service import get_editorial_state
from app.services.personnel_orders_editorial.basis_policy import resolve_basis_required
from app.services.personnel_orders_editorial.position_dictionary import document_nominative_personnel_order_position, localized_personnel_order_position
from app.services.personnel_order_termination_reason import termination_basis_is_explicit, termination_reason_basis_text, termination_reason_text
from app.services.personnel_order_kazakh_name import document_name_kk
from app.services.personnel_order_unpaid_leave_contract import UnpaidLeaveContractError, format_leave_date, period_clause_kk, period_clause_ru, period_text, unpaid_leave_period
from app.services.personnel_order_russian_reference_forms import russian_reference_case

_FIELDS=("title_ru","title_kk","preamble_ru","preamble_kk","body_template_ru","body_template_kk","basis_template_ru","basis_template_kk")
_TOKEN=re.compile(r"\{\{\s*([\w.]+)\s*\}\}")
AUDIT_INSERT_HOOK = None  # Test-only failpoint; production leaves this unset.
class TemplateApplicationError(ValueError):
 def __init__(self,message:str,conflict:bool=False): super().__init__(message); self.conflict=conflict

def _snapshot(payload:Mapping[str,Any],key:str,fallback:str,locale:str="ru")->str:
 value=payload.get(key)
 if isinstance(value,Mapping): return str(value.get(locale) or value.get("name") or "").strip() or fallback
 return str(payload.get(f"{key}_{locale}") or (value if locale=="ru" else "") or "").strip() or fallback
def _name(payload:Mapping[str,Any],employee:Mapping[str,Any]|None)->str:
 raw=payload.get("employee")
 if isinstance(raw,Mapping) and isinstance(raw.get("name"),Mapping):
  value=str(raw["name"].get("canonical") or "").strip()
  if value:return value
 return str(payload.get("source_employee_name") or (employee or {}).get("full_name") or "").strip()
def _mapped_text(value:Any,*keys:str)->str:
 if not isinstance(value,Mapping): return ""
 for key in keys:
  candidate=value.get(key)
  if isinstance(candidate,str) and candidate.strip(): return candidate.strip()
 return ""
def _unit_already_in_position(position:str,unit:str)->bool:
 """Match catalog titles across simple Russian/Kazakh case endings."""
 def keys(value:str)->list[str]:
  return [word[:5] for word in re.findall(r"\w+",value.casefold()) if len(word)>=4]
 unit_keys=keys(unit); position_keys=set(keys(position))
 return bool(unit_keys) and all(key in position_keys for key in unit_keys)
def _annual_leave_period_clause_kk(start:date,end:date)->str:
 if start == end: return f"{format_leave_date(start,'kk')} күні"
 if start.year == end.year and start.month == end.month:
  month=format_leave_date(start,'kk').split()[-1]
  period=f"{start.year} жылғы {start.day}–{end.day} {month}"
 elif start.year == end.year:
  period=f"{format_leave_date(start,'kk')} – {end.day} {format_leave_date(end,'kk').split()[-1]}"
 else:
  period=f"{format_leave_date(start,'kk')} – {format_leave_date(end,'kk')}"
 return f"{period} аралығында (соңғы күнін қоса алғанда)"
def _document_form_kk(payload:Mapping[str,Any],field:str)->str:
 """Read an explicit source/payload document form, never derive grammar."""
 forms=payload.get("document_forms_kk")
 aliases={
  "org_unit.document_genitive_kk":("org_unit_document_genitive_kk","org_unit_genitive","document_genitive_kk"),
  "position.document_possessive_kk":("position_document_possessive_kk","position_possessive","document_possessive_kk"),
  "employee.full_name_dative_kk":("employee_full_name_dative_kk","employee_dative","full_name_dative_kk"),
  "employee.full_name_genitive_kk":("employee_full_name_genitive_kk","employee_genitive","full_name_genitive_kk"),
 }
 direct=_mapped_text(forms,*aliases[field])
 if direct: return direct
 if field == "position.document_possessive_kk":
  direct=_mapped_text(payload,"position_document_possessive_kk")
  if direct:return direct
 # Historical source snapshots may have kept the form next to the entity.
 if field.startswith("org_unit."):
  return _mapped_text(payload.get("org_unit_name"),"document_genitive_kk","genitive_kk")
 if field.startswith("position."):
  return _mapped_text(payload.get("position_name"),"document_possessive_kk","possessive_kk")
 employee=payload.get("employee")
 name=employee.get("name") if isinstance(employee,Mapping) else None
 return _mapped_text(name,"full_name_dative_kk" if field.endswith("dative_kk") else "full_name_genitive_kk","dative_kk" if field.endswith("dative_kk") else "genitive_kk")
def _document_form_ru(payload:Mapping[str,Any],field:str)->str:
 forms=payload.get("document_forms_ru")
 aliases={"employee.full_name_dative_ru":("employee_full_name_dative_ru","employee_dative","full_name_dative_ru")}
 direct=_mapped_text(forms,*aliases[field])
 if direct:return direct
 employee=payload.get("employee")
 name=employee.get("name") if isinstance(employee,Mapping) else None
 return _mapped_text(name,"full_name_dative_ru","dative_ru")
def _order(conn:Any,order_id:int,*,lock:bool=True):
 from app.services.personnel_orders_command_service import require_active_personnel_order
 require_active_personnel_order(conn,order_id,lock=lock)
 suffix=" FOR UPDATE" if lock else ""
 order=conn.execute(text("SELECT * FROM public.personnel_orders WHERE order_id=:id"+suffix),{"id":order_id}).mappings().first()
 if not order or order["archived_at"] is not None or order["status"]!="DRAFT": raise TemplateApplicationError("Template application is available only for a non-archived DRAFT order.")
 items=conn.execute(text("SELECT * FROM public.personnel_order_items WHERE order_id=:id AND item_status='ACTIVE' ORDER BY item_number,item_id"),{"id":order_id}).mappings().all()
 if not items: raise TemplateApplicationError("Template application requires at least one ACTIVE item.")
 codes = {str(item["item_type_code"]) for item in items}
 if str(order['order_type_code']) not in ({next(iter(codes)), 'COMPOSITE'} if len(codes) == 1 else {'COMPOSITE'}): raise TemplateApplicationError('The active item type does not match the order type.')
 from app.services.personnel_order_item_templates import resolve_item_templates
 templates = resolve_item_templates(conn, order, list(items), allow_defaults=True, lock=lock)
 return order,list(items),templates

def _values(conn:Any,item:Mapping[str,Any],template:Mapping[str,Any]|None=None):
 if item["item_type_code"] == "PERSONAL_DATA_CHANGE":
  from app.services.personnel_order_personal_data_contract import personal_data_values
  try: return personal_data_values(item['payload'] or {}), [], []
  except ValueError as exc: raise TemplateApplicationError(str(exc)) from exc
 if item["item_type_code"] == "EDUCATION_INFORMATION_CHANGE":
  from app.services.personnel_order_education_template_contract import education_values
  try: return education_values(item['payload'] or {}), [], []
  except ValueError as exc: raise TemplateApplicationError(str(exc)) from exc
 if item["item_type_code"] == "SERVICE_LENGTH_CHANGE":
  from app.services.personnel_order_service_length_contract import service_length_values
  try: return service_length_values(item['payload'] or {}), [], []
  except ValueError as exc: raise TemplateApplicationError(str(exc)) from exc
 if item["item_type_code"] == "QUALIFICATION_CATEGORY":
  from app.services.personnel_order_category_contract import category_values
  try: return category_values(item['payload'] or {}), [], []
  except ValueError as exc: raise TemplateApplicationError(str(exc)) from exc
 employee=conn.execute(text("SELECT e.full_name,p.name position_name,ou.name org_unit_name FROM public.employees e LEFT JOIN public.positions p ON p.position_id=e.position_id LEFT JOIN public.org_units ou ON ou.unit_id=e.org_unit_id WHERE e.employee_id=:id"),{"id":item["employee_id"]}).mappings().first()
 payload=item["payload"] or {}; posru=_snapshot(payload,"position_name",str((employee or {}).get("position_name") or "")); unitru=_snapshot(payload,"org_unit_name",str((employee or {}).get("org_unit_name") or "")); poskk=_snapshot(payload,"position_name","","kk"); unitkk=_snapshot(payload,"org_unit_name","","kk"); warnings=[]; missing=[]
 if str(item["item_type_code"]) == "LEAVE.ANNUAL.RECALL":
  from app.services.personnel_order_recall_contract import values as recall_values
  try: return recall_values(payload, item.get("effective_date")), [], []
  except ValueError as exc: raise TemplateApplicationError(str(exc)) from exc
 if str(item["item_type_code"]) == "LEAVE.CHILDCARE.GRANT":
  from app.services.personnel_order_childcare_contract import childcare_values
  try: return childcare_values(payload, org_unit_ru=_snapshot(payload, "source_org_unit_name", unitru)), [], []
  except ValueError as exc: raise TemplateApplicationError(str(exc)) from exc
 unpaid=str(item["item_type_code"]) == "LEAVE.UNPAID.GRANT"
 if not unpaid and payload.get('position_document_form_status') != 'needs_review':
  if str(item["item_type_code"]) != "HIRE":
   poskk=poskk or localized_personnel_order_position(posru,"kk") or posru
  unitkk=unitkk or unitru
 forms={field:_document_form_kk(payload,field) for field in ("org_unit.document_genitive_kk","position.document_possessive_kk","employee.full_name_dative_kk","employee.full_name_genitive_kk")}
 # Stored forms apply to every supported template, including title tokens.
 saved_ru=_mapped_text(payload.get("document_forms_ru"),"position_document_nominative_ru")
 posru=saved_ru or _snapshot(payload,"source_position_name",posru)
 poskk=forms["position.document_possessive_kk"] or poskk
 unitru=_snapshot(payload,"source_org_unit_name",unitru)
 unitkk=forms["org_unit.document_genitive_kk"] or unitkk
 if unpaid:
  for field,value in forms.items():
   if not value:
    warnings.append({"code":"KK_DOCUMENT_FORM_MISSING","message":f"Missing confirmed document form: {field}."}); missing.append(field)
 canonical_name=_name(payload,employee)
 name_snapshot=payload.get("employee")
 name_parts=name_snapshot.get("name") if isinstance(name_snapshot,Mapping) else None
 values={"employee.full_name":canonical_name,"employee.full_name.kk":document_name_kk(canonical_name,name=name_parts if isinstance(name_parts,Mapping) else None),"employee.full_name_dative_ru":_document_form_ru(payload,"employee.full_name_dative_ru"),"position.title_ru":posru,"position.document_nominative_ru":document_nominative_personnel_order_position(posru),"position.title_kk":poskk,"org_unit.title_ru":unitru,"org_unit.title_kk":unitkk,**forms,"effective_date":str(item.get("effective_date") or ""),"effective_date_local":str(item.get("effective_date") or ""),"termination.reason.ru":termination_reason_text(payload.get("termination_reason") or payload.get("reason"),"ru"),"termination.reason.kk":termination_reason_text(payload.get("termination_reason") or payload.get("reason"),"kk"),"termination.unused_leave_days":str(payload.get("unused_leave_days") or ""),"basis":str(payload.get("basis") or "")}
 if str(item["item_type_code"]) == "HIRE":
  from app.services.personnel_order_hire_terms import hire_rate, hire_basis_text
  try: values['rate']=str(hire_rate(payload['employment_rate'])) if payload.get('employment_rate') not in (None,'') else ''
  except ValueError as exc: raise TemplateApplicationError(str(exc)) from exc
  documents=[]
  source_locale='ru'
  if item.get('order_id') and 'hire_basis' not in payload:
   source_locale=conn.execute(text('SELECT source_title_locale FROM personnel_orders WHERE order_id=:id'),{'id':item['order_id']}).scalar_one() or 'ru'
  if payload.get('basis_ids') or any(isinstance(entry,Mapping) and entry.get('basis_id') for entry in payload.get('basis_entries') or []):
   storage=conn.execute(text("SELECT storage_json FROM personnel_orders WHERE order_id=:id"),{'id':item['order_id']}).scalar_one() or {}
   documents=storage.get('basis_documents') or []
  values.update({f'basis.{locale}':hire_basis_text(payload,locale,documents,source_locale) for locale in ('ru','kk')})
  if isinstance(payload.get('hire_basis'),Mapping) and payload['hire_basis'].get('kk_intentionally_empty') is True and not values['basis.kk']:
   values['__hire_basis_kk_intentionally_empty']='1'
 if saved_ru: values["position.document_nominative_ru"]=saved_ru
 # New catalog snapshots keep nominal titles separate from grammatical forms.
 # Legacy payloads keep their existing resolution; no current catalog is read.
 for key,field in (("position_title_ru","position.title_ru"),("position_title_kk","position.title_kk"),("org_unit_title_kk","org_unit.title_kk")):
  if payload.get(key): values[field]=str(payload[key])
 # Orders created before locale snapshots retain a link to the immutable,
 # submitted application. Recover its Kazakh titles without changing the item.
 if str(item["item_type_code"]) == "LEAVE.ANNUAL.GRANT" and (not payload.get("position_title_kk") or not payload.get("org_unit_title_kk")):
  source=payload.get("source_application")
  app_id=source.get("application_id") if isinstance(source,Mapping) else None
  if app_id and item.get("order_id"):
   submitted=conn.execute(text("SELECT submitted_snapshot FROM public.personnel_employee_application_drafts WHERE application_id=:app AND personnel_order_id=:order"),{"app":app_id,"order":item["order_id"]}).scalar_one_or_none()
   context=(submitted or {}).get("context_snapshot") or {}
   employee_context=context.get("employee") or {}
   for entity,field,key in (("position","position.title_kk","position_title_kk"),("org_unit","org_unit.title_kk","org_unit_title_kk")):
    if not payload.get(key):
     title=(employee_context.get(entity) or {}).get("name_kk")
     if title: values[field]=str(title)
 if isinstance(payload.get("document_position"), Mapping):
  position=payload["document_position"]
  values["position.title_ru"]=str(position.get("name") or "")
  values["position.title_kk"]=str(position.get("name_kk") or "")
  values["position.document_nominative_ru"]=str(position.get("document_nominative_ru") or "")
  values["position.document_possessive_kk"]=str(position.get("document_possessive_kk") or "")
 if str(item["item_type_code"]) == "HIRE":
  if isinstance(payload.get('hire_position_manual_forms'), Mapping) and saved_ru:
   values['position.title_ru'] = saved_ru
   values['position.document_nominative_ru'] = saved_ru
  # A title snapshot is nominal catalog data, not the user's editable
  # wording for this order. Do not erase that wording with a missing name_kk.
  explicit_kk=forms["position.document_possessive_kk"]
  if explicit_kk:
   values["position.title_kk"]=explicit_kk
   values["position.document_possessive_kk"]=explicit_kk
 if isinstance(payload.get("document_org_unit"), Mapping):
  unit=payload["document_org_unit"]
  values["org_unit.title_ru"]=str(unit.get("name") or "")
  values["org_unit.title_kk"]=str(unit.get("name_kk") or "")
  values["org_unit.document_genitive_kk"]=str(unit.get("document_genitive_kk") or "")
 if str(item["item_type_code"]) == "LEAVE.ANNUAL.GRANT":
  values["position.dative_ru"]=(
   _mapped_text(payload.get("document_forms_ru"),"position_document_dative_ru")
   or russian_reference_case(values["position.title_ru"],"dative")
  )
  for locale,label in (("ru","Подразделение"),("kk","Бөлімшесі")):
   position_title=values[f"position.title_{locale}"]
   unit_title=values[f"org_unit.title_{locale}"]
   values[f"org_unit.clause_{locale}"]=(
    f" {label}: «{unit_title}»." if unit_title and not _unit_already_in_position(position_title,unit_title) else ""
   )
   values[f"org_unit.role_suffix_{locale}"]=(
    (f" (подразделение «{unit_title}»)" if locale=="ru" else f" («{unit_title}»)")
    if unit_title and not _unit_already_in_position(position_title,unit_title) else ""
   )
 if str(item["item_type_code"]) == "MATERIAL_ASSISTANCE":
  from decimal import Decimal, InvalidOperation
  detail=payload.get("material_assistance") or {}
  try: amount=Decimal(str(detail.get("amount_tenge")))
  except (InvalidOperation, TypeError, ValueError) as exc: raise TemplateApplicationError("Укажите сумму материальной помощи.") from exc
  if not amount.is_finite() or amount<=0: raise TemplateApplicationError("Сумма материальной помощи должна быть положительной.")
  values["material.amount_tenge"]=(f"{amount:,.0f}" if amount==amount.to_integral_value() else f"{amount:,.2f}").replace(",", " ").replace(".", ",")
  values["position.dative_ru"]=_mapped_text(payload.get("document_forms_ru"),"position_document_dative_ru") or russian_reference_case(values["position.title_ru"],"dative")
  values["org_unit.genitive_ru"]=_mapped_text(payload.get("document_forms_ru"),"org_unit_document_genitive_ru") or russian_reference_case(values["org_unit.title_ru"],"genitive")
  values["position.document_possessive_kk"]=forms["position.document_possessive_kk"] or str(payload.get("position_document_possessive_kk") or "")
  unit_ru=values["org_unit.genitive_ru"].strip()
  role_ru=values["position.dative_ru"].strip()
  if unit_ru and role_ru.casefold().endswith(unit_ru.casefold()):
   values["position.dative_ru"]=role_ru[:-len(unit_ru)].strip()
  unit_kk=values["org_unit.document_genitive_kk"].strip()
  role_kk=values["position.document_possessive_kk"].strip()
  if unit_kk and role_kk.casefold().startswith(unit_kk.casefold()):
   values["position.document_possessive_kk"]=role_kk[len(unit_kk):].strip()
  basis=conn.execute(text("SELECT basis_type,document_date,document_number FROM public.personnel_order_item_bases WHERE order_item_id=:id"),{"id":item["item_id"]}).mappings().first()
  if not basis or basis["basis_type"]!="PERSONAL_APPLICATION" or not basis["document_date"] or not basis["document_number"]:
   raise TemplateApplicationError("Укажите дату и номер заявления в основании приказа.")
  date_ru=format_leave_date(basis["document_date"],"ru")
  date_kk=format_leave_date(basis["document_date"],"kk")
  number=str(basis["document_number"])
  values["basis.application_reference_ru"]=f"личное заявление №{number} от {date_ru}"
  values["basis.application_reference_kk"]=f"қызметкердің {date_kk} күнгі №{number} жеке өтініші"
 if str(item["item_type_code"]) == "HIRE":
  from app.services.personnel_order_hire_wording import hire_department_destination_kk, hire_position_accusative_ru
  from app.services.personnel_order_transfer_name import confirmed_transfer_accusative
  values["employee.full_name.kk"] = _name(payload,employee)
  values["org_unit.destination_kk"] = hire_department_destination_kk(values["org_unit.title_kk"])
  ru_body = str((template or {}).get("body_template_ru") or "")
  if "Принять на работу {{employee.full_name}}" in ru_body:
   values["employee.full_name.hire_ru"] = confirmed_transfer_accusative(payload)
   if not values["employee.full_name.hire_ru"]:
    raise TemplateApplicationError("Уточните вручную ФИО в винительном падеже RU для приказа о приёме")
  if "на должность {{position.title_ru}}" in ru_body:
   # The approved catalog form is already the wording after «на должность».
   # Use it directly for multiword titles instead of trying to inflect the title.
   manual_ru = (saved_ru or str(payload.get("position_document_nominative_ru") or "").strip())
   try: values["position.title_ru"] = hire_position_accusative_ru(values["position.title_ru"], manual_ru)
   except ValueError as exc: raise TemplateApplicationError(str(exc)) from exc
 if unpaid:
  try: p=unpaid_leave_period(payload)
  except UnpaidLeaveContractError as exc: raise TemplateApplicationError(str(exc)) from exc
  start=p["start"]; end=p["end"]
  values.update({"leave.start_ru":format_leave_date(start,"ru") if start else "","leave.start_kk":format_leave_date(start,"kk") if start else "","leave.end_ru":format_leave_date(end,"ru") if end else "","leave.end_kk":format_leave_date(end,"kk") if end else "","leave.days":str(p["days"]),"leave.period_text_ru":period_text(p,"ru"),"leave.period_text_kk":period_text(p,"kk"),"leave.period_clause_ru":period_clause_ru(p),"leave.period_clause_kk":period_clause_kk(p)})
  basis=conn.execute(text("SELECT basis_type,document_date,document_number FROM public.personnel_order_item_bases WHERE order_item_id=:id"),{"id":item["item_id"]}).mappings().first()
  if basis and basis["basis_type"]=="PERSONAL_APPLICATION":
   if basis["document_date"]: values.update({"basis.application_date_ru":" от "+format_leave_date(basis["document_date"],"ru"),"basis.application_date_kk":" "+format_leave_date(basis["document_date"],"kk")+" күнгі"})
   if basis["document_number"]:values["basis.application_number_suffix"]=" № "+str(basis["document_number"])
 if str(item["item_type_code"]) == "LEAVE.ANNUAL.GRANT":
  raw_start=payload.get("leave_start") or item.get("period_start")
  raw_end=payload.get("leave_end") or item.get("period_end")
  try:
   start=raw_start if isinstance(raw_start,date) else date.fromisoformat(str(raw_start)) if raw_start else None
   end=raw_end if isinstance(raw_end,date) else date.fromisoformat(str(raw_end)) if raw_end else None
  except (TypeError,ValueError): start=end=None
  if start and end and end>=start:
   values.update({"leave.start_ru":format_leave_date(start,"ru"),
                  "leave.start_kk":format_leave_date(start,"kk"),
                  "leave.end_ru":format_leave_date(end,"ru"),
                  "leave.end_kk":format_leave_date(end,"kk"),
                  "leave.days":str(payload.get("leave_days") or (end-start).days+1),
                  "leave.period_clause_ru":period_clause_ru({"start":start,"end":end,"period_type":"SINGLE_DAY" if start==end else "CONTINUOUS_RANGE"}),
                  "leave.period_clause_kk":_annual_leave_period_clause_kk(start,end)})
  annual_basis=conn.execute(text("SELECT basis_type,document_date,document_number FROM public.personnel_order_item_bases WHERE order_item_id=:id"),{"id":item["item_id"]}).mappings().first()
  saved=payload.get("basis") if isinstance(payload.get("basis"),Mapping) else {}
  if annual_basis is None:
   annual_basis={"basis_type":saved.get("kind"),"document_date":saved.get("date"),"document_number":saved.get("number")}
  elif str(annual_basis.get("basis_type") or "").upper()==str(saved.get("kind") or "").upper():
   annual_basis={"basis_type":annual_basis.get("basis_type"),
                 "document_date":annual_basis.get("document_date") or saved.get("date"),
                 "document_number":annual_basis.get("document_number") or saved.get("number")}
  if str(annual_basis.get("basis_type") or "").upper() == "PERSONAL_APPLICATION":
   raw_date=annual_basis.get("document_date")
   try: application_date=raw_date if isinstance(raw_date,date) else date.fromisoformat(str(raw_date)) if raw_date else None
   except (TypeError,ValueError): application_date=None
   number=str(annual_basis.get("document_number") or "").strip()
   date_ru=format_leave_date(application_date,"ru") if application_date else ""
   date_kk=format_leave_date(application_date,"kk") if application_date else ""
   values["basis.application_reference_ru"]="личное заявление"+(f" №{number}" if number else "")+(f" от {date_ru}" if date_ru else "")
   values["basis.application_reference_kk"]="қызметкердің"+(f" {date_kk} күнгі" if date_kk else "")+(f" №{number}" if number else "")+" жеке өтініші"
   if application_date:
    values["basis.application_date_ru"]=" от "+format_leave_date(application_date,"ru")
    values["basis.application_date_kk"]=format_leave_date(application_date,"kk")+" күнгі "
   if annual_basis.get("document_number"):
    values["basis.application_number_suffix"]=" №"+str(annual_basis["document_number"])
 if str(item["item_type_code"]) == "TRANSFER":
  from app.services.personnel_order_transfer_name import confirmed_transfer_accusative
  values["employee.full_name_accusative_ru"] = confirmed_transfer_accusative(payload)
  if "transfer" in payload:
   from app.services.personnel_order_transfer_contract import transfer_values
   try: values.update(transfer_values(payload["transfer"]))
   except ValueError as exc: raise TemplateApplicationError(str(exc)) from exc
  else:
   values["rate"] = str(payload.get("to_rate") or "")
 if str(item["item_type_code"]) == "SUPPLEMENTARY_PAY" and "allowance" in payload:
  from app.services.personnel_order_supplementary_pay_contract import values as supplementary_values
  try: values.update(supplementary_values(payload['allowance'],payload.get('allowance_recipient'),item.get('effective_date')))
  except ValueError as exc: raise TemplateApplicationError(str(exc)) from exc
 from app.services.personnel_order_work_allowance_contract import enabled as work_allowance_enabled, values as work_allowance_values
 if str(item["item_type_code"]) == "CONCURRENT_DUTY_START" and work_allowance_enabled(template or {}):
  try: values.update(work_allowance_values(payload.get("concurrent"), payload.get("replacement"), item.get("effective_date")))
  except ValueError as exc: raise TemplateApplicationError(str(exc)) from exc
 elif str(item["item_type_code"]) == "CONCURRENT_DUTY_START" and "replacement" in payload:
  from app.services.personnel_order_service_area_contract import enabled,values as area_values
  from app.services.personnel_order_replacement_contract import replacement_values, variant, optional_placement
  try:
   if enabled(template or {}):values.update(area_values(payload.get('concurrent'),payload['replacement'],item.get('effective_date'),payload.get('allowance_recipient')))
   else:values.update(replacement_values(payload.get("concurrent"), payload["replacement"], item.get("effective_date"), variant(template or {}) or None, optional_placement=optional_placement(template or {})))
  except ValueError as exc: raise TemplateApplicationError(str(exc)) from exc
 elif str(item["item_type_code"]) == "CONCURRENT_DUTY_START" and "concurrent" in payload:
  from app.services.personnel_order_concurrent_contract import concurrent_values
  try: values.update(concurrent_values(payload["concurrent"],item.get("effective_date")))
  except ValueError as exc: raise TemplateApplicationError(str(exc)) from exc
 if str(item["item_type_code"]) == "CONCURRENT_DUTY_END" and "concurrent" in payload:
  from app.services.personnel_order_concurrent_end_contract import cessation_values
  try: values.update(cessation_values(payload["concurrent"],item.get("effective_date")))
  except ValueError as exc: raise TemplateApplicationError(str(exc)) from exc
 if str(item["item_type_code"]) in {"HIRE", "TRANSFER", "CONCURRENT_DUTY_START"}:
  from app.services.personnel_orders_editorial.generators import format_personnel_order_date_numeric, _format_date_from
  day = str(item.get("effective_date") or "")
  values.update({"effective_date.ru":format_personnel_order_date_numeric(day), "effective_date.kk":_format_date_from(day,"kk") if day else ""})
 if str(item["item_type_code"]) == "TRANSFER":
  from app.services.personnel_order_russian_reference_forms import russian_order_unit_name
  from app.services.personnel_orders_editorial.generators import _format_rate_value
  values["org_unit.title_ru"] = russian_order_unit_name(values["org_unit.title_ru"])
  if values.get("rate"):
   values["rate.ru"] = _format_rate_value(values["rate"])
 from app.services.personnel_order_medical_specialty import specialty_values
 try: values.update(specialty_values(str(item['item_type_code']),payload,template or {}))
 except ValueError as exc: raise TemplateApplicationError(str(exc)) from exc
 return values,warnings,missing
def _render(template:Mapping[str,Any],values:Mapping[str,str], *, draft_preview:bool=False, item_only:bool=False):
 try: template=printable_template(template,preview=draft_preview or item_only)
 except ValueError as exc: raise TemplateApplicationError(str(exc)) from exc
 texts={k:template[k] for k in _FIELDS}
 if template.get('item_type_code') == 'EDUCATION_INFORMATION_CHANGE':
  from app.services.personnel_order_education_template_contract import bind_editor_texts
  texts = bind_editor_texts(texts)
 if draft_preview:
  from app.services.personnel_order_template_draft_service import _validate
  _validate(texts,str(template["item_type_code"]),require_complete=False)
 else: validate_template_texts(str(template["item_type_code"]),texts)
 if template.get('item_type_code') == 'QUALIFICATION_CATEGORY':
  from app.services.personnel_order_category_classifier_contract import classifier_template_texts
  texts = classifier_template_texts(texts, values)
 from app.services.personnel_order_medical_specialty import specialty_texts
 try: texts=specialty_texts(texts,str(template['item_type_code']),values)
 except ValueError as exc: raise TemplateApplicationError(str(exc)) from exc
 missing=set()
 from app.services.personnel_order_service_area_contract import enabled
 optional_tokens={'replacement.clause','allowance.term'} if enabled(texts) else set()
 if template.get('item_type_code') == 'LEAVE.ANNUAL.GRANT':
  optional_tokens.update({'org_unit.clause_ru','org_unit.clause_kk','org_unit.role_suffix_ru','org_unit.role_suffix_kk'})
 if template.get('item_type_code') == 'EDUCATION_INFORMATION_CHANGE':
  optional_tokens.update({'education.level_ru', 'education.level_kk', 'education.specialty_ru', 'education.specialty_kk'})
 if template.get('item_type_code') == 'QUALIFICATION_CATEGORY':
  from app.services.personnel_order_category_classifier_contract import is_classifier_template
  if is_classifier_template(texts): optional_tokens.update({'medical_specialty.clause_ru','medical_specialty.clause_kk'})
 from app.services.personnel_order_work_allowance_contract import enabled as work_enabled
 if work_enabled(texts): optional_tokens.add('concurrent.rate')
 def each(key,value):
  if template.get('item_type_code') == 'HIRE' and key in ('body_template_ru', 'body_template_kk'):
   from app.services.personnel_order_hire_position_quotes import hire_body_template_without_position_quotes
   value = hire_body_template_without_position_quotes(value)
   if key == 'body_template_kk':
    from app.services.personnel_order_hire_wording import hire_body_template_with_department
    value = hire_body_template_with_department(value)
  if template.get('item_type_code') == 'PERSONAL_DATA_CHANGE':
   from app.services.personnel_order_personal_data_contract import adapt_identity_date_clause
   value = adapt_identity_date_clause(value, values)
  source_text = value
  def repl(match):
   token=match.group(1)
   # Historical transfer templates used the canonical or dative token after
   # «Перевести». Resolve only that grammatical position; KK and titles keep
   # their original name. Never derive an accusative from a saved dative.
   if (template.get('item_type_code') == 'TRANSFER' and key == 'body_template_ru'
       and re.search(r'Перевести\s*$', source_text[:match.start()], re.IGNORECASE)
       and token in {'employee.full_name', 'employee.full_name_dative_ru', 'employee.full_name_accusative_ru'}):
    token = 'employee.full_name_accusative_ru'
   if (template.get('item_type_code') == 'HIRE' and key == 'body_template_ru'
       and re.search(r'Принять\s+на\s+работу\s*$', source_text[:match.start()], re.IGNORECASE)
       and token == 'employee.full_name'):
    token = 'employee.full_name.hire_ru'
   value=values.get(f"{token}.{'kk' if key.endswith('_kk') else 'ru'}",values.get(token,""))
   value=format_template_rate(str(template['item_type_code']),token,value)
   missing.add(token) if not value.strip() and token not in optional_tokens and not token.startswith("basis.application_") else None
   return value
  return _TOKEN.sub(repl,value)
 result={key:('' if key=='basis_template_kk' and template.get('item_type_code')=='HIRE' and values.get('__hire_basis_kk_intentionally_empty')=='1'
              else value if item_only and key.startswith(("title_", "preamble_")) else each(key,value)) for key,value in texts.items()}
 if missing:
  if template.get("item_type_code") == "HIRE":
   messages=(["Укажите ставку"] if 'rate' in missing else []) + (["Заполните основание"] if 'basis' in missing else [])
   remaining=missing-{'rate','basis'}
   if remaining: messages.append('Заполните обязательные данные шаблона: ' + ', '.join(sorted(remaining)))
   raise TemplateApplicationError('. '.join(messages))
  if template.get("item_type_code") == "TRANSFER":
   labels={"rate":"ставка после перевода", "basis":"основание перевода", "position.title_ru":"новая должность (RU)", "position.title_kk":"новая должность (KK)", "org_unit.title_ru":"новое подразделение (RU)", "org_unit.title_kk":"новое подразделение (KK)", "employee.full_name":"ФИО сотрудника", "effective_date":"дата перевода"}
   labels['employee.full_name_dative_ru']='ФИО в дательном падеже (RU)'
   labels['employee.full_name_accusative_ru']='подтверждённое ФИО в винительном падеже (RU); заполните вручную'
   raise TemplateApplicationError("Заполните обязательные данные шаблона: " + ", ".join(labels.get(field,field) for field in sorted(missing)))
  raise TemplateApplicationError("Required template data is missing: " + ", ".join(sorted(missing)))

 return result
def _blocks(conn,order_id,item_ids):
 return conn.execute(text("SELECT editorial_block_id block_id,'ORDER' scope,NULL::bigint order_item_id,locale,block_type,generated_text,override_text,revision FROM public.personnel_order_editorial_blocks WHERE order_id=:id UNION ALL SELECT item_editorial_block_id,'ITEM',order_item_id,locale,block_type,generated_text,override_text,revision FROM public.personnel_order_item_editorial_blocks WHERE order_item_id=ANY(:items)"),{"id":order_id,"items":item_ids}).mappings().all()
def _preview(conn,order_id,*,lock=True):
 order,items,templates=_order(conn,order_id,lock=lock); template=templates[int(items[0]["item_id"])]; combined=len({t["template_version_id"] for t in templates.values()})>1 or order["order_type_code"]=="COMPOSITE"; item_ids=[int(x["item_id"]) for x in items]; entries=[]
 for item in items:
  item_template=templates[int(item["item_id"])]
  warnings,missing_data=[],[]


def render_item_template(conn:Any,item:Mapping[str,Any],template:Mapping[str,Any],values:Mapping[str,str], *, item_only:bool=False):
 """Respect an explicit termination document, otherwise show the selected reason."""
 payload=item.get('payload') or {}
 reason=payload.get('termination_reason')
 if str(item.get('item_type_code') or '').upper() != 'TERMINATION' or not reason:
  return _render(template,values,item_only=item_only)
 # All eight fields remain valid during rendering. This copy never edits a
 # published version or an order's saved template snapshot.
 rendering_template={**template,'basis_template_ru':'{{termination.reason}}','basis_template_kk':'{{termination.reason}}'}
 rendered=_render(rendering_template,values,item_only=item_only)
 basis=conn.execute(text('SELECT basis_type,subject_employee_id,document_date,document_number,free_text FROM public.personnel_order_item_bases WHERE order_item_id=:id'),{'id':item['item_id']}).mappings().first()
 explicit=termination_basis_is_explicit(basis)
 manual_text=str((basis or {}).get('free_text') or '').strip() if explicit else ''
 if not manual_text and not explicit and isinstance(payload.get('basis'),str):manual_text=payload['basis'].strip()
 if explicit and not manual_text:
  from app.services.personnel_orders_editorial.generators import generate_basis_text
  fact={'item_type_code':'TERMINATION','basis_type':basis['basis_type'],'subject_employee_id':basis.get('subject_employee_id'),
        'subject_employee_name':values.get('employee.full_name'),'document_date':str(basis.get('document_date') or ''),
        'document_number':basis.get('document_number'),'free_text':basis.get('free_text')}
  for locale in ('ru','kk'):rendered[f'basis_template_{locale}']=generate_basis_text(locale,fact)['generated_text']
 else:
  for locale in ('ru','kk'):rendered[f'basis_template_{locale}']=manual_text or termination_reason_basis_text(reason,locale)
 return rendered
def _blocks(conn,order_id,item_ids):
 return conn.execute(text("SELECT editorial_block_id block_id,'ORDER' scope,NULL::bigint order_item_id,locale,block_type,generated_text,override_text,revision FROM public.personnel_order_editorial_blocks WHERE order_id=:id UNION ALL SELECT item_editorial_block_id,'ITEM',order_item_id,locale,block_type,generated_text,override_text,revision FROM public.personnel_order_item_editorial_blocks WHERE order_item_id=ANY(:items)"),{"id":order_id,"items":item_ids}).mappings().all()
def _preview(conn,order_id,*,lock=True):
 order,items,templates=_order(conn,order_id,lock=lock); template=templates[int(items[0]["item_id"])]; combined=len({t["template_version_id"] for t in templates.values()})>1 or order["order_type_code"]=="COMPOSITE"; item_ids=[int(x["item_id"]) for x in items]; entries=[]
 for item in items:
  item_template=templates[int(item["item_id"])]
  warnings,missing_data=[],[]
  try:
   values,warnings,missing_data=_values(conn,item,item_template)
   rendered=render_item_template(conn,item,item_template,values,item_only=combined)
  except TemplateApplicationError as exc:
   missing_data.append(str(exc)); rendered={"body_template_ru":"","body_template_kk":"","basis_template_ru":"","basis_template_kk":""}
  entries.append({"order_item_id":int(item["item_id"]),"item_number":int(item["item_number"]),"template":{key:item_template[key] for key in ("template_version_id","version_number","item_type_code")},"current":{},"proposed":{"body_ru":rendered["body_template_ru"],"body_kk":rendered["body_template_kk"],"basis_ru":rendered["basis_template_ru"],"basis_kk":rendered["basis_template_kk"]},"warnings":warnings,"missing_data":missing_data,"blocked":bool(missing_data)})
 blocks=_blocks(conn,order_id,item_ids)
 for entry in entries:entry["current"]={f"{x['locale']}:{x['block_type']}":dict(x) for x in blocks if x["order_item_id"]==entry["order_item_id"]}
 overrides=[{"block_id":x["block_id"],"scope":x["scope"],"block_type":str(x["block_type"]).upper(),"language":str(x["locale"]).upper(),"order_item_id":x["order_item_id"]} for x in blocks if (x["override_text"] or "").strip()]
 prior=conn.execute(text("SELECT a.template_application_id application_id,a.template_version_id,t.version_number template_version_number,a.applied_at,a.applied_by_user_id FROM public.personnel_order_template_applications a JOIN public.personnel_order_template_versions t ON t.template_version_id=a.template_version_id WHERE a.order_id=:id ORDER BY a.applied_at DESC,a.template_application_id DESC LIMIT 1"),{"id":order_id}).mappings().first()
 printed=printable_template(template,preview=True)
 if template['item_type_code'] in {'SERVICE_LENGTH_CHANGE', 'EDUCATION_INFORMATION_CHANGE'} and not entries[0]['blocked']:
  values, _, _ = _values(conn, items[0], template)
  printed = _render(template, values)
 result={"available":True,"template":{"template_version_id":template["template_version_id"],"version_number":template["version_number"],"item_type_code":template["item_type_code"]},"has_overrides":bool(overrides),"override_blocks":overrides,"has_prior_application":bool(prior),"last_application":dict(prior) if prior else None,"order_current":{f"{x['locale']}:{x['block_type']}":dict(x) for x in blocks if x["scope"]=="ORDER"},"order_proposed":{k:printed[k] for k in ("title_ru","title_kk","preamble_ru","preamble_kk")},"items":entries,"order_revision":order["document_revision"]}
 if combined:
  from app.services.personnel_order_item_templates import common_order_text
  result["order_proposed"] = common_order_text(conn,order_id,result["order_proposed"])
 if not combined and template["item_type_code"] == "LEAVE.CHILDCARE.GRANT":
  from app.services.personnel_order_childcare_contract import without_directive
  result["order_proposed"] = {k: without_directive(v) if k.startswith("preamble_") else v for k,v in result["order_proposed"].items()}
 if len(entries)==1: result["current"]={**result["order_current"],**entries[0]["current"]}; result["proposed"]={**result["order_proposed"],**{f"{k}_template_{lang}":entries[0]["proposed"][f"{k}_{lang}"] for k in ("body","basis") for lang in ("ru","kk")}}
 return result
def preview_template_application(order_id:int)->dict[str,Any]:
 with engine.connect() as conn:return _preview(conn,order_id,lock=False)
def apply_template_application(order_id:int,actor_user_id:int,*,expected_document_revision:int,confirm_replace_overrides:bool=False,confirm_reapply:bool=False)->dict[str,Any]:
    with engine.begin() as conn:
        apply_template_application_tx(conn, order_id, actor_user_id,
            expected_document_revision=expected_document_revision,
            confirm_replace_overrides=confirm_replace_overrides, confirm_reapply=confirm_reapply)
    return get_editorial_state(order_id)


def apply_template_application_tx(conn: Any, order_id: int, actor_user_id: int, *,
    expected_document_revision: int, confirm_replace_overrides: bool = False,
    confirm_reapply: bool = False) -> None:
    preview = _preview(conn, order_id)
    order, items, templates = _order(conn, order_id)
    template = templates[int(items[0]["item_id"])]
    blocked = [str(entry["item_number"]) for entry in preview["items"] if entry.get("blocked")]
    if blocked:
        if template["item_type_code"] == "TRANSFER":
            raise TemplateApplicationError("Не удалось применить шаблон. " + "; ".join(f"Пункт {entry['item_number']}: " + ", ".join(entry["missing_data"]) for entry in preview["items"] if entry.get("blocked")))
        raise TemplateApplicationError("Template application is blocked for item(s): " + ", ".join(blocked))
    if int(order["document_revision"]) != expected_document_revision:
        raise TemplateApplicationError("Order revision conflict.", True)
    if preview["has_overrides"] and not confirm_replace_overrides:
        raise TemplateApplicationError("Manual overrides require explicit replacement confirmation.", True)
    if preview["has_prior_application"] and not confirm_reapply:
        raise TemplateApplicationError("Template was already applied; explicit reapply confirmation is required.", True)
    before = _blocks(conn, order_id, [int(x["item_id"]) for x in items])
    for lang in ("ru", "kk"):
        for block in ("title", "preamble"):
            conn.execute(text("""
                INSERT INTO public.personnel_order_editorial_blocks
                    (order_id, locale, block_type, generated_text, generated_at)
                VALUES (:id, :l, :b, :v, now())
                ON CONFLICT (order_id, locale, block_type) DO UPDATE
                SET generated_text=EXCLUDED.generated_text, override_text=NULL,
                    generated_at=now(), revision=public.personnel_order_editorial_blocks.revision+1,
                    updated_at=now()
            """), {"v": preview["order_proposed"][f"{block}_{lang}"], "id": order_id, "l": lang, "b": block})
    item_types = {int(item["item_id"]): str(item["item_type_code"]) for item in items}
    for entry in preview["items"]:
        for lang in ("ru", "kk"):
            for block in ("body", "basis"):
                conn.execute(text("""
                    INSERT INTO public.personnel_order_item_editorial_blocks
                        (order_item_id, locale, block_type, generated_text, generated_at, basis_required)
                    VALUES (:id, :l, :b, :v, now(), :basis_required)
                    ON CONFLICT (order_item_id, locale, block_type) DO UPDATE
                    SET generated_text=EXCLUDED.generated_text, override_text=NULL,
                        generated_at=now(), revision=public.personnel_order_item_editorial_blocks.revision+1,
                        updated_at=now()
                """), {"v": entry["proposed"][f"{block}_{lang}"], "id": entry["order_item_id"],
                       "l": lang, "b": block,
                       "basis_required": block == "basis" and resolve_basis_required(item_types[entry["order_item_id"]])[0]})
    if AUDIT_INSERT_HOOK:
        AUDIT_INSERT_HOOK()
    # One history row per exact version; old multi-item snapshots remain readable.
    for version_id in dict.fromkeys(t["template_version_id"] for t in templates.values()):
        entries = [entry for entry in preview["items"] if templates[entry["order_item_id"]]["template_version_id"] == version_id]
        selected = templates[entries[0]["order_item_id"]]
        conn.execute(text("INSERT INTO public.personnel_order_template_applications(order_id,order_item_id,template_version_id,template_snapshot,rendered_snapshot,previous_editorial_blocks,applied_by_user_id) VALUES(:o,:i,:t,CAST(:s AS jsonb),CAST(:r AS jsonb),CAST(:p AS jsonb),:a)"), {"o": order_id, "i": entries[0]["order_item_id"], "t": version_id, "s": json.dumps(template_text_snapshot(selected, _FIELDS), ensure_ascii=False), "r": json.dumps({"order": rendered_order_snapshot(preview["order_proposed"], template), "items": entries}, ensure_ascii=False, default=str), "p": json.dumps([dict(x) for x in before], default=str), "a": actor_user_id})

"""Explicit sheet/range import; neither units nor Excel formulas are evaluated."""
from __future__ import annotations
from pathlib import Path
import re
from .data import CurveError,validate_points


def column_index(value):
    if type(value) is int:result=value
    elif isinstance(value,str) and re.fullmatch("[A-Za-z]+",value.strip()):
        result=0
        for char in value.strip().upper():result=result*26+ord(char)-64
    else:raise CurveError("Choose a column letter or a one-based column number")
    if not 1<=result<=16384:raise CurveError("Column is outside the Excel worksheet range")
    return result


def workbook_sheets(path):
    path=Path(path)
    if path.suffix.lower()==".xls":
        import xlrd
        book=xlrd.open_workbook(path,on_demand=True)
        try:return tuple({"name":s.name,"rows":s.nrows,"columns":s.ncols} for s in book.sheets())
        finally:book.release_resources()
    if path.suffix.lower() not in {".xlsx",".xlsm"}:raise CurveError("Choose an .xlsx, .xlsm or .xls workbook")
    from openpyxl import load_workbook
    book=load_workbook(path,read_only=True,data_only=False,keep_links=False)
    try:return tuple({"name":s.title,"rows":s.max_row or 0,"columns":s.max_column or 0} for s in book.worksheets)
    finally:book.close()


def read_excel_xy(path,*,sheet,x_column="A",y_column="B",first_row=1,last_row=None,skip_blank_rows=True):
    path=Path(path);x,y=column_index(x_column),column_index(y_column)
    if x==y:raise CurveError("X and Y must use different worksheet columns")
    if type(first_row) is not int or first_row<1 or (last_row is not None and (type(last_row) is not int or last_row<first_row)):raise CurveError("Choose an ordered, one-based row range")
    rows=[]
    def append(values,row):
        if all(v is None or v=="" for v in values) and skip_blank_rows:return
        try:rows.append(validate_points([values],increasing=False)[0])
        except CurveError as exc:raise CurveError(f"Sheet {sheet}, row {row}: {exc}") from None
    if path.suffix.lower()==".xls":
        import xlrd
        book=xlrd.open_workbook(path,on_demand=True)
        try:
            if sheet not in book.sheet_names():raise CurveError("The selected sheet does not exist")
            s=book.sheet_by_name(sheet);end=s.nrows if last_row is None else last_row
            if end>s.nrows or max(x,y)>s.ncols:raise CurveError("The selected range extends beyond the populated worksheet")
            for row in range(first_row,end+1):
                cells=[s.cell(row-1,col-1) for col in (x,y)]
                if any(c.ctype in {xlrd.XL_CELL_DATE,xlrd.XL_CELL_BOOLEAN,xlrd.XL_CELL_ERROR} for c in cells):raise CurveError(f"Sheet {sheet}, row {row}: date, boolean and error cells are not XY numbers")
                append([c.value for c in cells],row)
        finally:book.release_resources()
    else:
        if path.suffix.lower() not in {".xlsx",".xlsm"}:raise CurveError("Choose an .xlsx, .xlsm or .xls workbook")
        from openpyxl import load_workbook
        book=load_workbook(path,read_only=True,data_only=False,keep_links=False)
        cached=load_workbook(path,read_only=True,data_only=True,keep_links=False)
        try:
            if sheet not in book.sheetnames:raise CurveError("The selected sheet does not exist")
            s=book[sheet];end=s.max_row if last_row is None else last_row
            if end>s.max_row or max(x,y)>s.max_column:raise CurveError("The selected range extends beyond the populated worksheet")
            args=dict(min_row=first_row,max_row=end,min_col=min(x,y),max_col=max(x,y))
            for row,(cells,cache_cells) in enumerate(zip(s.iter_rows(**args),cached[sheet].iter_rows(**args)),first_row):
                pair=[cells[col-min(x,y)] for col in (x,y)]
                values=[]
                for index,c in zip((x,y),pair):
                    value=c
                    if c.data_type=="f":
                        value=cache_cells[index-min(x,y)]
                        if value.value is None:raise CurveError(f"Sheet {sheet}, row {row}: formula has no saved numeric result; recalculate and save the workbook first")
                    if value.data_type in {"e","b","d"} or value.is_date:raise CurveError(f"Sheet {sheet}, row {row}: errors, booleans and dates are not XY numbers")
                    values.append(value.value)
                append(values,row)
        finally:book.close();cached.close()
    return validate_points(rows)

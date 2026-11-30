from datetime import datetime
from pathlib import Path
import math
import pytest
from caelab_prep.reconstruction.curves import (CurveError,AxisReference,LinearCalibration,parse_xy_text,
    validate_points,interpolate,read_excel_xy,workbook_sheets)


def test_numeric_clipboard_order_and_linear_interpolation():
    assert parse_xy_text("0\t-1D-3\r\n2.5E-2\t3.25\r\n1\t4")==((0,-.001),(.025,3.25),(1,4))
    for text in ("0 1\n0 2","1 2\n0 4","0 1\n\n2 3","0 1 2","0 NaN"):
        with pytest.raises(CurveError):parse_xy_text(text)
    with pytest.raises(CurveError):validate_points([(0,True)])
    assert interpolate([(0,-2),(2,6),(5,3)],1)==2
    assert interpolate([(0,-2),(2,6),(5,3)],3)==5
    with pytest.raises(CurveError):interpolate([(0,0),(1,1)],1.01)


def test_four_reference_linear_calibration_handles_skew_rotation_and_negative_axes():
    def pixel(x,y):return (100+20*x+7*y,500-3*x-30*y)
    calibration=LinearCalibration(AxisReference(pixel(0,5),0,pixel(10,5),10),AxisReference(pixel(4,8),8,pixel(4,-2),-2))
    for x,y in ((2.5,1.25),(-3,-4),(0,0),(12,9)):
        assert calibration.point(pixel(x,y))==pytest.approx((x,y),abs=1e-12)
    with pytest.raises(CurveError):AxisReference((1,1),0,(1,1),1)
    with pytest.raises(CurveError):AxisReference((1,1),0,(2,2),0)
    with pytest.raises(CurveError):LinearCalibration(AxisReference((0,0),0,(1,1),1),AxisReference((0,1),0,(2,3),1))


def test_xlsx_explicit_sheet_columns_range_blanks_and_no_conversion(tmp_path):
    from openpyxl import Workbook
    book=Workbook();book.active.title="Metadata";sheet=book.create_sheet("Load XY")
    sheet.append(["Ignore","X (ms)","Ignore","Y (kN)"]);sheet.append([0,0,0,12.25]);sheet.append([0,None,0,None]);sheet.append([0,1000,0,20.5]);sheet.append([0,2000,0,30.75])
    path=tmp_path/"curve.xlsx";book.save(path);book.close()
    assert [s["name"] for s in workbook_sheets(path)]==["Metadata","Load XY"]
    assert read_excel_xy(path,sheet="Load XY",x_column="B",y_column=4,first_row=2,last_row=5)==((0,12.25),(1000,20.5),(2000,30.75))
    with pytest.raises(CurveError,match="row 3"):read_excel_xy(path,sheet="Load XY",x_column="B",y_column="D",first_row=2,last_row=5,skip_blank_rows=False)
    with pytest.raises(CurveError,match="row 1"):read_excel_xy(path,sheet="Load XY",x_column="B",y_column="D")
    with pytest.raises(CurveError,match="different"):read_excel_xy(path,sheet="Load XY",x_column="B",y_column="B")
    with pytest.raises(CurveError,match="beyond"):read_excel_xy(path,sheet="Load XY",x_column="B",y_column="D",last_row=6)


@pytest.mark.parametrize("value",[None,True,datetime(2020,1,1),"=2+2","#DIV/0!","NaN"])
def test_xlsx_rejects_partial_blank_boolean_date_formula_error_nonfinite(tmp_path,value):
    from openpyxl import Workbook
    book=Workbook();sheet=book.active;sheet.append([0,0]);sheet.append([1,value]);path=tmp_path/"invalid.xlsx";book.save(path);book.close()
    with pytest.raises(CurveError,match="row 2"):read_excel_xy(path,sheet="Sheet")


def test_real_biff8_xls_sheet_selection_values_and_boolean_rejection():
    path=Path(__file__).with_name("fixtures")/"independent_xy.xls"
    assert [s["name"] for s in workbook_sheets(path)]==["Load XY","Invalid"]
    assert read_excel_xy(path,sheet="Load XY",x_column="A",y_column="C",first_row=2)==((0,12.25),(1000,20.5),(2000,30.75))
    with pytest.raises(CurveError,match="boolean"):read_excel_xy(path,sheet="Invalid")

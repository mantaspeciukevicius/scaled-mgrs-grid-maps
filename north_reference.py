"""North references for a projected print sheet."""
from datetime import date

from pygeomag import GeoMag
from pyproj import Proj
from reportlab.lib.colors import HexColor, white
from reportlab.lib.units import mm


def north_angles(lat, lon, epsg, day):
    first = date(day.year, 1, 1)
    year = day.year + (day-first).days / (date(day.year+1, 1, 1)-first).days
    true_from_grid = -Proj(f'EPSG:{epsg}').get_factors(lon,lat).meridian_convergence
    declination = GeoMag().calculate(lat,lon,0,year).d if 2025 <= year < 2030 else None
    return true_from_grid,declination


def draw_north_reference(canvas, right, top, lat, lon, epsg):
    day = date.today()
    true, declination = north_angles(lat,lon,epsg,day)
    x,y = right-55*mm,top-29*mm
    ink = HexColor('#233b32')
    canvas.saveState()
    canvas.setFillColor(white)
    canvas.setStrokeColor(ink)
    canvas.setLineWidth(.4)
    canvas.rect(x,y,54*mm,28*mm,stroke=1,fill=1)
    canvas.setFillColor(ink)
    canvas.setFont('Helvetica-Bold',7)
    for i,(label,angle) in enumerate((
        ('GN',0),('TN',true),('MN',None if declination is None else true+declination)
    )):
        centre=x+(9+17*i)*mm
        canvas.drawCentredString(centre,y+13*mm,label)
        if angle is None:
            continue
        canvas.saveState()
        canvas.translate(centre,y+17*mm)
        canvas.rotate(-angle)
        arrow=canvas.beginPath()
        for j,(dx,dy) in enumerate(((-.35,0),(.35,0),(.35,4),(1.6,4),(0,7),(-1.6,4),(-.35,4))):
            (arrow.lineTo if j else arrow.moveTo)(dx*mm,dy*mm)
        arrow.close()
        canvas.drawPath(arrow,fill=1,stroke=0)
        canvas.restoreState()

    def bearing(value):
        return f'{abs(value):.1f}° '+('E' if value>=0 else 'W')

    canvas.setFont('Helvetica',6)
    canvas.drawString(x+2*mm,y+9*mm,f'True from grid {bearing(true)}')
    if declination is not None:
        canvas.drawString(x+2*mm,y+5.5*mm,
                          f'Decl. {bearing(declination)} | Mag. from grid {bearing(true+declination)}')
        canvas.drawString(x+2*mm,y+2*mm,f'WMM2025 · {day.isoformat()} · sheet centre')
    else:
        canvas.drawString(x+2*mm,y+5.5*mm,'Magnetic north unavailable for this model date')
    canvas.restoreState()

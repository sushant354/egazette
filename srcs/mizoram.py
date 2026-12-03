import os
import re
import json
import datetime
import urllib.parse
from http.cookiejar import CookieJar

import numbr

from .basegazette import BaseGazette
from ..utils import utils

PATTERN = r"Volume No\s+([^\s/]+)\s*/Issue\s+No\s+([\w()]+)\s+of\s+(\d{4})"
GZNUM = "gznum"
YEAR = "year"

class Mizoram(BaseGazette):
    def __init__(self, name, storage_manager):
        BaseGazette.__init__(self, name, storage_manager)
        self.baseurl     = 'https://www.mizoramassembly.in'
        self.gazette_url = urllib.parse.urljoin(self.baseurl,'/gazette')
        self.cookiejar   = CookieJar()

    def sync(self, fromdate, todate, event):
        newdownloads = []

        from_year = fromdate.year
        to_year   = todate.year

        for year in range(from_year, to_year+1):
            if event.is_set():
                self.logger.warning('Exiting prematurely as timer event is set.')
                break

            self.logger.info('Year %s', year)

            tmprel = os.path.join(self.name, str(year))
            dls = self.download_oneyear(tmprel, year)
            self.logger.info('Got %d gazettes for year %s.' % (len(dls), year))
            newdownloads.extend(dls)

        return newdownloads
    
    def get_cookies(self):
        self.download_url(self.baseurl, savecookies = self.cookiejar)
    
    def parse_token(self, webpage):
        token = None
        parsed_webpage = self.parse_webpage(webpage)
        if parsed_webpage:
            inputs = parsed_webpage.select('form > input')
            for inp in inputs:
                name = inp.get('name')
                if name and name == '_token':
                    val = inp.get('value')
                    if val:
                       token = val
                       break
        self.logger.debug(f"Token:{token}.")
        return token

    def get_webpage(self, url, referer = None, postdata = None, encodepost = False, fixurl = True):
        response = self.download_url(
                url,
                loadcookies=self.cookiejar,
                savecookies=self.cookiejar,
                referer=referer,
                postdata = postdata,
                encodepost = encodepost,
                fixurl = fixurl
            )
        if response:
            webpage = response.webpage
        if not webpage:
            self.logger.error(f'web page not found for url : {url}.')
            return None 
        return webpage
    
    def get_token(self):
        referer = urllib.parse.urljoin(self.baseurl, "/")
        webpage = self.get_webpage(self.gazette_url, referer = referer)
        if webpage:
            return self.parse_token(webpage)
        return None

    def download_oneyear(self, relpath, year):
        self.get_cookies()
        token = self.get_token()
        newdls = []
        gazette_types = ['General', 'Extra Ordinary', 'Zoram Hriattirna']
        if not token:
            self.logger.warning('Could not process, token not available.')
        else:
            for type in gazette_types:
                dls = self.download_gazette(type, token, year, relpath)
                self.logger.debug(f"Got {len(dls)} gazettes for type-{type}, year-{year}.")
                newdls.extend(dls)

        return newdls
    
    def encode_url(self, gazette_url, payload):
        encode_data = urllib.parse.urlencode(payload)
        url = urllib.parse.urljoin(gazette_url,f"?{encode_data}")
        return url
    
    def download_gazette(self, gazette_type, token, year, relpath):
        postdata = {
            '_token'       : token,
            'gazette_type' : gazette_type,
            'year'         : year
        }

        url = self.encode_url(self.gazette_url,postdata)
        webpage = self.get_webpage(url = url,fixurl = False)
        dls = self.result_page(webpage, gazette_type, relpath, year)
        return dls

    def parse_webpage(self, webpage):
        parser = 'html.parser'
        parse_result = utils.parse_webpage(webpage, parser)

        return parse_result
    
    def result_page(self, webpage, gazette_type, relpath, year):
        newdls = []

        if not webpage:
            return newdls

        parsed_webpage = self.parse_webpage(webpage)
        trs = parsed_webpage.select('tbody > tr')

        if not trs:
            return newdls
    
        for tr in trs:
            dls =  self.handle_link(tr, gazette_type, relpath, year)
            if dls:
                newdls.append(dls)
        
        next_page = parsed_webpage.select_one("nav ul li a[rel='next']")
        if next_page:
            next_page_url = next_page.get('href')
            if next_page_url:
                next_webpage = self.get_webpage(next_page_url, fixurl = False)
                dls = self.result_page(next_webpage, gazette_type, relpath, year)
                if dls:
                    newdls.extend(dls)
        return newdls
    
    def parse_metainfo(self,tr):
        metainfo = utils.MetaInfo()

        tds = tr.find_all('td')
        gurl = None
        for i, td in enumerate(tds):
            c = utils.get_tag_contents(td).strip()
            a_tag = td.find('a', href=True)
            if c:
                if i == 0:
                    metainfo.set_gznum(c)
                elif i == 1:
                    metainfo.set_title(c)
                elif i == 2:
                    metainfo.set_gztype(c)
                elif i == 3 and a_tag:
                    gurl = a_tag['href']
                    
        return metainfo, gurl
    
    def get_filename(self, gznum):
        match = re.search(PATTERN, gznum)

        if match:
            volume_no = match.group(1)
            issue_no =  match.group(2)
            year = match.group(3)
        filename = volume_no + "-" + issue_no + "-" + year
        return filename
        
    def handle_link(self, tr, gazette_type, relpath, year):
        metainfo, gurl = self.parse_metainfo(tr)
        metainfo.set_year(year)
        filename = gazette_type + "-" + self.get_filename(metainfo.get("gznum"))
        tmprel = os.path.join(relpath,filename)

        if gurl and self.save_gazette(relurl = tmprel, gurl = gurl, metainfo = metainfo):
            return tmprel

        return None


# New site (JSON API). Registered as 'mizoram' in datasrcs; the old class above
# is kept for reference, the old site has no data after 2024.
class MizoramNew(BaseGazette):
    PER_PAGE = 100
    # new site's type -> type name in relpaths of the old site (keeps relpaths stable)
    TYPE_MAP = {'regular': 'General', 'extraordinary': 'Extra Ordinary'}

    def __init__(self, name, storage_manager):
        BaseGazette.__init__(self, name, storage_manager)
        self.baseurl = 'https://egazette.mizoram.gov.in'
        self.api_url = urllib.parse.urljoin(self.baseurl, '/api/gazettes')

    def get_volume(self, volume):
        # new site has roman volumes (XXXIX), old site had numbers (39).
        # Falls back to the original string if it is not a valid roman numeral.
        v = str(volume).strip()
        num = numbr.romanToInt(v)
        return v if num is None else str(num)

    def sync(self, fromdate, todate, event):
        newdownloads = []
        for year in range(fromdate.year, todate.year + 1):
            if event.is_set():
                self.logger.warning('Exiting prematurely as timer event is set.')
                break
            self.logger.info('Year %s', year)
            dls = self.download_oneyear(os.path.join(self.name, str(year)), year, fromdate, todate)
            self.logger.info('Got %d gazettes for year %s.' % (len(dls), year))
            newdownloads.extend(dls)
        return newdownloads

    def get_records(self, year):
        records = []
        page = 1
        while True:
            params = {'status': 'published', 'year': year, 'per_page': self.PER_PAGE, 'page': page}
            url = self.api_url + '?' + urllib.parse.urlencode(params)
            response = self.download_url(url, headers = {'Accept': 'application/json'})
            try:
                result = json.loads(response.webpage)['gazettes']
            except Exception:
                self.logger.warning('Unable to get/parse %s', url)
                break
            records.extend(result['data'])
            if page >= result['last_page']:
                break
            page += 1
        return records

    def get_metainfo(self, record, gztype, year):
        metainfo = utils.MetaInfo()
        # same gznum format as the old site
        metainfo.set_gznum('Volume No %s/Issue No %s of %s' % (self.get_volume(record['volume_no']), record['issue_no'], year))
        metainfo.set_title(record['subject'])
        metainfo.set_gztype(gztype)
        metainfo.set_year(year)
        metainfo.set_date(datetime.datetime.strptime(record['issue_date'], '%Y-%m-%d').date())
        if record.get('category'):
            metainfo.set_field('category', record['category']['name'])
        depts = [d['name'] for d in record.get('departments') or []]
        if depts:
            metainfo.set_department(', '.join(depts))
        return metainfo

    def download_oneyear(self, relpath, year, fromdate = None, todate = None):
        newdls = []
        used = set()

        # lowest id first so that a clashing name stays stable across runs
        for record in sorted(self.get_records(year), key = lambda r: r['id']):
            media = record.get('media')
            if not media or not media.get('path'):
                self.logger.warning('No pdf for gazette id %s, skipping.', record['id'])
                continue
            gztype = self.TYPE_MAP.get(record['type'])
            if gztype is None:
                self.logger.warning('Unknown type %s for id %s', record['type'], record['id'])
                continue

            filename = '%s-%s-%s-%s' % (gztype, self.get_volume(record['volume_no']), record['issue_no'], year)
            # (type, volume, issue, year) is not unique on the site
            if filename in used:
                filename = '%s-%s' % (filename, record['id'])
            used.add(filename)

            # name is decided on the whole year above, so it stays stable for partial ranges
            issue_date = datetime.datetime.strptime(record['issue_date'], '%Y-%m-%d').date()
            if fromdate and issue_date < fromdate.date():
                continue
            if todate and issue_date > todate.date():
                continue

            tmprel = os.path.join(relpath, filename)
            gurl   = urllib.parse.urljoin(self.baseurl, media['path'])
            metainfo = self.get_metainfo(record, gztype, year)
            if self.save_gazette(relurl = tmprel, gurl = gurl, metainfo = metainfo):
                newdls.append(tmprel)
        return newdls

"""Optional test fixtures from google/fleurs (CC BY 4.0), no redistribution."""
import io
from pathlib import Path
import tarfile
import httpx


def fetch(language,config):
    url='https://huggingface.co/datasets/google/fleurs/resolve/main/data/'+config+'/'
    with httpx.Client(follow_redirects=True,timeout=60) as client:
        metadata=client.get(url+'dev.tsv')
        metadata.raise_for_status()
        references={row[1]:row[3] for line in metadata.text.splitlines() if len(row:=line.split('\t'))>=4}
        with client.stream('GET',url+'audio/dev.tar.gz',headers={'Range':'bytes=0-4194303'}) as response:
            if response.status_code not in (200,206):
                raise RuntimeError(str(response.status_code))
            data=io.BytesIO()
            for part in response.iter_bytes(65536):
                data.write(part)
                if data.tell()>=4194304: break
        data.seek(0)
        with tarfile.open(fileobj=data,mode='r|gz') as files:
            for member in files:
                name=Path(member.name).name
                if member.isfile() and name in references and 96000<member.size<815000:
                    root=Path('.venv')
                    (root/(language+'.wav')).write_bytes(files.extractfile(member).read())
                    (root/(language+'.txt')).write_text(references[name],encoding='utf8')
                    print(language,name)
                    return
        raise ValueError('No short clip')


if __name__=='__main__':
    for pair in [('hi','hi_in'),('ta','ta_in'),('es','es_419')]:
        fetch(*pair)

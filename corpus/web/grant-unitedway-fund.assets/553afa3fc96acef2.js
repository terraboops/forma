/// <reference path="../../types/types.d.ts" />
/// <reference path="../js/jotform.js" />
/**
 * http://github.com/valums/file-uploader
 * 
 * Multiple file upload component with progress-bar, drag-and-drop. 
 * � 2010 Andrew Valums ( andrew(at)valums.com ) 
 * 
 * Licensed under GNU GPL 2 or later, see license.txt.
 */    

//
// Helper functions
//

var qq = qq || {};

// store uploaded files to add thumbnail (control_uploadv2)
qq.uploadedFiles = {};
qq.uploadedFileNames = [];

/**
 * How long `_notify` waits before issuing an announcement, so the DOM
 * change and the focus move that precede it have settled into the
 * accessibility tree first. One value for every announcement in this
 * component -- deliberately not tuned per screen reader, which is a
 * target that never converges.
 */
qq.ANNOUNCE_DELAY = 100;

qq.getUniqueFileName = function (fileName) {
    // Check if the name already exists
    if (qq.uploadedFileNames.includes(fileName)) {
        // Generate a unique identifier
        var name = fileName.substring(0, fileName.lastIndexOf('.'));
        var extension = fileName.substring(fileName.lastIndexOf('.'));
        var uniqueId = (Math.random() + 1).toString().substring(2) % 10000;
        fileName = `${name}_${uniqueId}${extension}`;
    }

    // Add the file name to the list of uploaded names
    qq.uploadedFileNames.push(fileName);

    return fileName;
};

/**
 * Emre: to protect submit button enable/disable problem (43334)
 */
qq.disableSubmitButton = function() {
    if ($$('.form-submit-button')) {
        $$('.form-submit-button').each(function(b) {
            //Emre: submit button problem (51335)
            if (b.className != "form-submit-button lastDisabled") {
                if (b.classList.contains('js-new-sacl-button') && b.innerHTML !== JotForm.texts.pleaseWait) {
                    b.oldText = b.innerHTML;
                }
                b.disable();
                b.addClassName("for-upload disabled");
            }
        });
    }
};

qq.enableSubmitButton = function() {
    var liSize = $$('ul.qq-upload-list li').size() - $$('ul.qq-upload-list li.qq-upload-fail').size();
    if (liSize == $$('ul.qq-upload-list li.qq-upload-success').size()) {
        if ($$('.form-submit-button')) {
            $$('.form-submit-button').each(function(b) {
                //Emre: submit button problem (51335)
                if (b.className!="form-submit-button lastDisabled") {
                    b.enable();
                    if (b.className.indexOf("disabled") > -1) {
                        b.removeClassName("disabled");
                        b.removeClassName("for-upload");
                    } else {
                        // don't rewrite classname when hide field on card form (1871152)
                        if (!qq.hasClass(b, 'jfInput-button')) {
                            b.className = "form-submit-button";
                        }
                    }
                    if (b.oldText === undefined && typeof CardForm !== "undefined" && CardForm.layoutParams.reviewBeforeSubmit !== null) {
                        // This should be temporary. If you are here, then ask sercan.
                        b.innerHTML = CardForm.layoutParams.reviewBeforeSubmit.reviewText;
                    } else {
                        b.innerHTML = b.oldText || JotForm.texts.submitButtonText || 'Submit';
                    }
                }
            });
        }
	}
};

/**
 * Adds all missing properties from second obj to first obj
 */ 
qq.extend = function(first, second){
    for (var prop in second){
        first[prop] = second[prop];
    }
};  

/**
 * Searches for a given element in the array, returns -1 if it is not present.
 * @param {Number} [from] The index at which to begin the search
 */
qq.indexOf = function(arr, elt, from){
    if (arr.indexOf){ return arr.indexOf(elt, from); }
    
    from = from || 0;
    var len = arr.length;    
    
    if (from < 0){ from += len;}  

    for (; from < len; from++){  
        if (from in arr && arr[from] === elt){  
            return from;
        }
    }  
    return -1;  
}; 
    
qq.getUniqueId = (function(){
    var id = 0;
    return function(){ return id++; };
})();

//
// Events

qq.attach = function(element, type, fn){
    if (element.addEventListener){
        element.addEventListener(type, fn, false);
    } else if (element.attachEvent){
        element.attachEvent('on' + type, fn);
    }
};
qq.detach = function(element, type, fn){
    if (element.removeEventListener){
        element.removeEventListener(type, fn, false);
    } else if (element.attachEvent){
        element.detachEvent('on' + type, fn);
    }
};

qq.preventDefault = function(e){
    if (e.preventDefault){
        e.preventDefault();
    } else{
        e.returnValue = false;
    }
};

//
// Node manipulations

/**
 * Insert node a before node b.
 */
qq.insertBefore = function(a, b){
    b.parentNode.insertBefore(a, b);
};
qq.remove = function(element){
    element.parentNode.removeChild(element);
};

qq.contains = function(parent, descendant){       
    // compareposition returns false in this case
    if (parent == descendant){ return true; }
    
    if (parent.contains){
        return parent.contains(descendant);
    } else {
        return !!(descendant.compareDocumentPosition(parent) & 8);
    }
};

/**
 * Creates and returns element from html string
 * Uses innerHTML to create an element
 */
qq.toElement = (function(){
    var div = document.createElement('div');
    return function(html){
        div.innerHTML = html;
        var element = div.firstChild;
        div.removeChild(element);
        return element;
    };
})();

//
// Node properties and attributes

/**
 * Sets styles for an element.
 * Fixes opacity in IE6-8.
 */
qq.css = function(element, styles){
    if (styles.opacity !== null){
        if (typeof element.style.opacity != 'string' && typeof(element.filters) != 'undefined'){
            styles.filter = 'alpha(opacity=' + Math.round(100 * styles.opacity) + ')';
        }
    }
    qq.extend(element.style, styles);
};
qq.hasClass = function(element, name){
    var re = new RegExp('(^| )' + name + '( |$)');
    return re.test(element.className);
};
qq.addClass = function(element, name){
    if (!qq.hasClass(element, name)){
        element.className += ' ' + name;
    }
};
qq.removeClass = function(element, name){
    var re = new RegExp('(^| )' + name + '( |$)');
    element.className = element.className.replace(re, ' ').replace(/^\s+|\s+$/g, "");
};
qq.setText = function(element, text){
    element.innerText = text;
    element.textContent = text;
};

//
// Selecting elements

qq.children = function(element){
    var children = [],
    child = element.firstChild;

    while (child){
        if (child.nodeType == 1){
            children.push(child);
        }
        child = child.nextSibling;
    }

    return children;
};

qq.getByClass = function(element, className){
    if (element && element.querySelectorAll){
        return element.querySelectorAll('.' + className);
    }

    var result = [];
    var candidates = element.getElementsByTagName("*");
    var len = candidates.length;

    for (var i = 0; i < len; i++){
        if (qq.hasClass(candidates[i], className)){
            result.push(candidates[i]);
        }
    }
    return result;
};

/**
 * obj2url() takes a json-object as argument and generates
 * a querystring. pretty much like jQuery.param()
 * 
 * how to use:
 *
 *    `qq.obj2url({a:'b',c:'d'},'http://any.url/upload?otherParam=value');`
 *
 * will result in:
 *
 *    `http://any.url/upload?otherParam=value&a=b&c=d`
 *
 * @param  Object JSON-Object
 * @param  String current querystring-part
 * @return String encoded querystring
 */
qq.obj2url = function(obj, temp, prefixDone){
    var uristrings = [],
        prefix = '&',
        add = function(nextObj, i){
            var nextTemp = temp 
                ? (/\[\]$/.test(temp)) // prevent double-encoding
                   ? temp
                   : temp+'['+i+']'
                : i;
            if ((nextTemp != 'undefined') && (i != 'undefined')) {  
                uristrings.push(
                    (typeof nextObj === 'object') 
                        ? qq.obj2url(nextObj, nextTemp, true)
                        : (Object.prototype.toString.call(nextObj) === '[object Function]')
                            ? encodeURIComponent(nextTemp) + '=' + encodeURIComponent(nextObj())
                            : encodeURIComponent(nextTemp) + '=' + encodeURIComponent(nextObj)                                                          
                );
            }
        }, i; 

    if (!prefixDone && temp) {
      prefix = (/\?/.test(temp)) ? (/\?$/.test(temp)) ? '' : '&' : '?';
      uristrings.push(temp);
      uristrings.push(qq.obj2url(obj));
    } else if ((Object.prototype.toString.call(obj) === '[object Array]') && (typeof obj != 'undefined') ) {
        // we wont use a for-in-loop on an array (performance)
        for (i = 0, len = obj.length; i < len; ++i){
            add(obj[i], i);
        }
    } else if ((typeof obj != 'undefined') && (obj !== null) && (typeof obj === "object")){
        // for anything else but a scalar, we will use for-in-loop
        for (i in obj){
            add(obj[i], i);
        }
    } else {
        uristrings.push(encodeURIComponent(temp) + '=' + encodeURIComponent(obj));
    }

    return uristrings.join(prefix)
                     .replace(/^&/, '')
                     .replace(/%20/g, '+'); 
};

//
//
// Uploader Classes
//
//

qq = qq || {};
    
/**
 * Creates upload button, validates upload, but doesn't create file list or dd. 
 */
qq.FileUploaderBasic = function(o){
    this._options = {
        // set to true to see the server response
        debug: false,
        action: '/server/upload',
        params: {},
        button: null,
        multiple: true,
        maxConnections: 3,
        fileLimit: 0,
        // validation        
        allowedExtensions: [],               
        sizeLimit: 0,   
        minSizeLimit: 0,
        cancelText: 'Cancel',
        ofText: 'of',                             
        // events
        // return false to cancel submit
        onSubmit: function(id, fileName){},
        onProgress: function(id, fileName, loaded, total){},
        onComplete: function(id, fileName, responseJSON){},
        onCancel: function(id, fileName){},
        onEditFileName: function(id, fileName) {},
        // messages                
        messages: {
            typeError: "{file} has invalid extension. Only {extensions} are allowed.",
            sizeError: "{file} is too large, maximum file size is {sizeLimit}.",
            minSizeError: "{file} is too small, minimum file size is {minSizeLimit}.",
            emptyError: "{file} is empty, please select files again without it.",
            onLeave: "The files are being uploaded, if you leave now the upload will be cancelled.",
            fileLimitError: "Only {fileLimit} file uploads allowed.",
            invalidCharError: '{file} cannot be uploaded because its name contains a "#" character. Please rename the file and try again.'
        },
        showMessage: function (message) {
            alert(message);
        }               
    };
    qq.extend(this._options, o);

    if (JotForm.uploadServerURL) {
        qq.extend(this._options, { action: JotForm.uploadServerURL });
    }
        
    // number of files being uploaded
    this._filesInProgress = 0;
    this._handler = this._createUploadHandler(); 
    if (this._options.button){ 
        this._button = this._createUploadButton(this._options.button);
    }
                        
    this._preventLeaveInProgress();
};
   
qq.FileUploaderBasic.prototype = {
    setParams: function(params){
        this._options.params = params;
    },
    getInProgress: function(){
        return this._filesInProgress;         
    },
    _createUploadButton: function(element){
        var self = this;
        
        return new qq.UploadButton({
            element: element,
            multiple: this._options.multiple && qq.UploadHandlerXhr.isSupported(),
            onChange: function(input){
                self._isRealImage(input);
            }        
        });           
    },    
    _createUploadHandler: function(){
        var self = this,
            handlerClass;        
        
        if(qq.UploadHandlerXhr.isSupported()){           
            handlerClass = 'UploadHandlerXhr';                        
        } else {
            handlerClass = 'UploadHandlerForm';
        }

        var handler = new qq[handlerClass]({
            debug: this._options.debug,
            action: this._options.action,         
            maxConnections: this._options.maxConnections,   
            onProgress: function(id, fileName, loaded, total){                
                self._onProgress(id, fileName, loaded, total);
                self._options.onProgress(id, fileName, loaded, total);                    
            },            
            onComplete: function(id, fileName, result, file){
                self._onComplete(id, fileName, result, file);
                self._options.onComplete(id, fileName, result, file);
            },
            onCancel: function(id, fileName){
                self._onCancel(id, fileName);
                self._options.onCancel(id, fileName);
            }
        });

        return handler;
    },    
    _preventLeaveInProgress: function(){
        var self = this;
        
        qq.attach(window, 'beforeunload', function(e){
            if (!self._filesInProgress){return;}
            
            e = e || window.event;
            // for ie, ff
            e.returnValue = self._options.messages.onLeave;
            // for webkit
            return self._options.messages.onLeave;
        });        
    },    
    _onSubmit: function(id, fileName){
        this._filesInProgress++;  
    },
    _onProgress: function(id, fileName, loaded, total){        
    },
    _onComplete: function(id, fileName, result){
        this._filesInProgress--;                 
        if (result.error){
            this._options.showMessage(result.error);
        }             
    },
    _onCancel: function(id, fileName){
        this._filesInProgress--;        
    },
    _onInputChange: function(input, isErrorOccured){
        JotForm.corrected(input);
        if(!isErrorOccured) {
            if (this._handler instanceof qq.UploadHandlerXhr) {
                this._uploadFileList(input.files);
                if (JotForm && JotForm.isSourceTeam && window.getFilesOfInput) {
                    setTimeout(function() {
                        window.getFilesOfInput(input).then(function(files) {
                            files.file.forEach(function(file) {
                                var previewItem = document.querySelector('li[actual-filename="'+ file.fileName +'"]');
                                if (previewItem) {
                                    var img = document.createElement('img');
                                    img.src = file.data;
                                    img.width = 48;
                                    img.height = 48;
                                    var span = document.createElement('span');
                                    span.className = 'qq-file-preview';
                                    span.append(img);
                                    previewItem.insertAdjacentElement('afterbegin', span);
                                    new Viewer(img);
                                }
                            });
                        });
                    }, 1500);
                }
            } else {
                if (this.validateFile(input) !== true) {
                    this._error(validateFile, fileName);
                    return false;
                }

                this._uploadFile(input);
            }
        } else {
            JotForm.errored(input, "You have uploaded an invalid image file type.");
        }

        // ** cardform hack ** cards listens for change but targeted input is removed from DOM so cannot detect which card
        // fire a manual change event from the parent to simulate a similar affect
        var parent = input.parentElement;
        if (parent) {
            var event = document.createEvent('HTMLEvents');
            event.initEvent('change', true, true);
            parent.dispatchEvent(event);
        }
        // ** end of cardForm hack

        this._button.reset();
    },
    _isRealImageCheckRecursive: function(files, onComplete) {
        var self = this;

        // Error occurence check
        var errorOccurences = [];

        // Byte to string converter
        var ab2str = function (buf) {
            var binaryString = '',
                 bytes = new Uint8Array(buf),
                 length = bytes.length;
            for (var i = 0; i < length; i++) {
                 binaryString += String.fromCharCode(bytes[i]);
            }
            return binaryString;
        };

        // Check to see if file content is valid
        var realFileCheck = function(files, index) {
            // End of recursion test
            if(files.length === index) {
                // Check if any error occured
                var isErrorOccured = errorOccurences.some(function(val) {
                    return val;
                });

                return onComplete(isErrorOccured);
            }

            var file = files[index];
            var fileName = file.name;
            var fileExt = fileName.substring(fileName.lastIndexOf('.') + 1, fileName.length);
            var hasImageExtension = self._checkImageExtension(fileExt);
            var isCheckPossible = file.type.indexOf('image') > -1 && hasImageExtension
            && typeof window.FileReader != 'undefined' && typeof window.ImageInfo != 'undefined';
            
            // Indicates whether real image check is possible or should be done
            if(!isCheckPossible) {
                errorOccurences.push(false);
                return realFileCheck(files, index + 1);
            }

            //initiate the FileReader
            var binary_reader = new FileReader();
            
            // On file upload complete
            binary_reader.onloadend = function (e) {
                 var args = {
                     filename: file.name,
                     size: file.size,
                     binary: ab2str(e.target.result)
                 };

                ImageInfo.loadInfo(args, function () {
                    var info = ImageInfo.getAllFields(fileName);
                    
                    // Assign validity
                    errorOccurences.push(info.format === 'UNKNOWN');

                    // Check other files too before reaching conculusion
                    return realFileCheck(files, index + 1);
                });
            }
            
            //read file as buffer array (binaryString is deprecated)
            binary_reader.readAsArrayBuffer(file);
        };

        // Initial call
        realFileCheck(files, 0);
    },
    _isRealImage: function(input){
        // Copying this reference
        var self = this;

        self._isRealImageCheckRecursive(input.files, function(isErrorOccured) {
            self._onInputChange(input, isErrorOccured);
        });
    },  
    _checkImageExtension: function(fileExt) {
        // Valid file extensions
        var validatedImageExt = ['jpeg', 'jpg', 'png', 'gif', 'bmp'];
        return (validatedImageExt.indexOf(fileExt.toLowerCase()) > -1);
    },   
    _uploadFileList: function(files){
        var i;
        for (i=0; i<files.length; i++) {
            this._uploadFile(files[i]);
        }
    },
    _isFileuploadv2: function () {
        var uploadBtn = this._listElement.up('.form-line').querySelector('.jfUpload-button');
        return uploadBtn && uploadBtn.dataset.version === 'v2';
    },
    _uploadFile: function(fileContainer) {
        qq.disableSubmitButton();

        var fileName = qq.getUniqueFileName(fileContainer.name);
        this._options.params.name = fileName;

        fileContainer = new File([fileContainer], fileName, {
            type: fileContainer.type,
            lastModified: fileContainer.lastModified
        });
        fileContainer.filename = fileName;

        var id = this._handler.add(fileContainer);
        fileName = this._handler.getName(id);
        if (this._options.onSubmit(id, fileName) !== false){
            this._onSubmit(id, fileName);

            var item = this._getItemByFileId(id);   
            if (item) {
                item.writeAttribute('actual-filename', fileName);
            }            

            var checkFileLimit = this._checkFileLimit();
            if (checkFileLimit !== true) {
                this._onComplete(id, fileName, {
                    error: checkFileLimit
                }, fileContainer);
                this._error(checkFileLimit, fileName);
                return false;
            }

            var validateFile = this._validateFile(fileContainer);
            if (validateFile !== true) {
                this._onComplete(id, fileName, {
                    error: validateFile
                }, fileContainer);
                this._error(validateFile, fileName);
                return false;
            }
            this._handler.upload(id, this._options.params);
            if (this._isFileuploadv2()) {
                qq.uploadedFiles[fileContainer.name] = fileContainer;
            }
        }
    },      
    _validateFile: function(file){
        var fileInfo = this._getFileInfo(file);
        var name = fileInfo.name;
        var size = fileInfo.size;
        
        //Emre: name returns 'file' in IE and it cause problem when conditions are used (50566)
        if (name == 'file'){
        	return false;
        }

        // The "#" char is reserved as a delimiter in the stored upload value
        // ("filename#fileServer"), so it cannot be part of an uploaded filename.
        if (name.indexOf('#') !== -1){
            return 'invalidCharError';
        }

        if (! this._isAllowedExtension(name)){            
            return 'typeError';
            
        } else if (size === 0){            
            return 'emptyError';
                                                     
        } else if (size && this._options.sizeLimitActive !== 'No' && this._options.sizeLimit && size > this._options.sizeLimit){            
            return 'sizeError';
                        
        } else if (size && this._options.sizeLimitActive !== 'No' && size < this._options.minSizeLimit){
            return 'minSizeError';            
        }
        
        return true;
    },
    _checkFileLimit: function() {
        // check filelimit is exists
        if (this._options.fileLimit <= 0) {
            return true;
        }

        var uploadListElement = this._element.select('.qq-upload-list');
        var fileUploaderExists = uploadListElement.length > 0;
        var fileCount = uploadListElement[0].select('li').length;
        var deletedFiles = uploadListElement[0].select('li.file-deleted').length;
        var failUploads = uploadListElement[0].select('li.qq-upload-fail').length;
        var validFiles = fileCount - deletedFiles - failUploads;

        var isThereMoreFileThanLimit = fileUploaderExists && validFiles > this._options.fileLimit;
        if (isThereMoreFileThanLimit) {
            return 'fileLimitError';
        }

        return true;
    },
    _getFileInfo: function(file){
        var name, size;
        // check if file exists
        if (!file){
            return {name: '', size: 0};
        }

        if (file.value){
            // it is a file input            
            // get input value and remove path to normalize
            name = file.value.replace(/.*(\/|\\)/, "");
        } else {
            // fix missing properties in Safari
            //Emre: to prevent file name problem in firefox7 (47183)
            name = file.fileName ? file.fileName : file.name; 
            //Emre: to prevent file.fileSize being undefined in Firefox 7 - fileSize cannot be "0" (48526)
            size = file.fileSize ? file.fileSize : file.size;
        }

        return {
            name: name, 
            size: size
        };
    },
    _error: function (code, fileName) {
        this._options.showMessage(this._formatErrorMessage(code, fileName));
        // SR announcement for failures is handled in `_onComplete` as part
        // of the unified batch-end summary. Per-item rich error context is
        // attached to the failed <li> via aria-invalid + aria-errormessage
        // so AT users hear the specific reason as they navigate the list.
    },
    /**
     * Resolve a validation message code (key in `_options.messages`) into
     * a fully substituted string, replacing the supported {file},
     * {extensions}, {sizeLimit}, {minSizeLimit}, {fileLimit} tokens.
     */
    _formatErrorMessage: function(code, fileName) {
        var messages = this._options.messages || {};
        if (!Object.prototype.hasOwnProperty.call(messages, code)) return '';
        var message = messages[code];
        var replace = function (token, replacement) { message = message.replace(token, replacement); };
        replace('{file}', this._formatFileName(fileName, this._listElement.clientWidth));
        replace('{extensions}', (this._options.allowedExtensions || []).join(', '));
        replace('{sizeLimit}', this._formatSize(this._options.sizeLimit));
        replace('{minSizeLimit}', this._formatSize(this._options.minSizeLimit));
        replace('{fileLimit}', this._options.fileLimit);
        return message;
    },
    /**
     * Element that announcements are anchored to.
     *
     * The upload list is the anchor rather than `.fileupload-input`:
     * `qq.UploadButton.reset()` destroys and recreates that input on every
     * file selection, and the ariaNotify polyfill discards a queued message
     * whose element is no longer connected, so an announcement anchored to
     * the input can be dropped between the call and the utterance. The list
     * is built once with the field, is never replaced, and carries a list
     * role plus an accessible name, so it stays in the accessibility tree.
     *
     * @returns {Element | Document}
     */
    _announceTarget: function() {
        if (this._listElement && this._listElement.isConnected) {
            return this._listElement;
        }
        return document;
    },
    /**
     * Announce a message to assistive tech via the Element.ariaNotify API
     * (polyfilled by `@jotforminc/aria-notify-polyfill`, shipped with every
     * form render).
     *
     * Every caller announces from a callback that has just mutated the DOM
     * (row added or removed, conditions re-run) and moved focus. Announcing
     * in that same task puts the message behind the focus utterance, which
     * wins, and resolves the anchor against a DOM that is still mid-change.
     * So the announcement is issued a tick later instead, once the mutation
     * and the focus move are in the accessibility tree, and the anchor is
     * resolved at that point rather than up front.
     *
     * @param {string} message Text to announce.
     * @param {'high'|'normal'} [priority='normal'] 'high' for errors
     *   (assertive), 'normal' for status updates (polite).
     */
    _notify: function(message, priority) {
        if (!message) return;
        var self = this;
        setTimeout(function() {
            const target = self._announceTarget();
            if (target && typeof target.ariaNotify === 'function') {
                target.ariaNotify(message, { priority: priority === 'high' ? 'high' : 'normal' });
            }
        }, qq.ANNOUNCE_DELAY);
    },
    /**
     * Build a human-readable failure reason for a single file. Validation
     * failures arrive as a message code (key into `_options.messages`)
     * and need template substitution; server failures arrive as a plain
     * string. Falls back to a generic message when nothing usable is
     * provided.
     */
    _buildItemErrorText: function(result, fileName) {
        const error = result && result.error;
        const messages = this._options.messages || {};
        if (typeof error === 'string' && Object.prototype.hasOwnProperty.call(messages, error)) {
            return this._formatErrorMessage(error, fileName);
        }
        if (typeof error === 'string' && error) return error;
        return 'Upload failed for ' + fileName + '.';
    },
    /**
     * Tag a failed file's <li> with aria-invalid + aria-errormessage,
     * pointing at a visually-hidden span that holds the rich reason. AT
     * users navigating the list hear the specific failure context for
     * each row instead of just a field-level invalid state.
     */
    _setItemErrorState: function(item, id, errorText) {
        if (!item || !errorText) return;
        const errorId = 'qq-upload-error-' + id;
        let errorNode = item.querySelector('#' + errorId);
        if (!errorNode) {
            errorNode = document.createElement('span');
            errorNode.id = errorId;
            errorNode.className = 'sr-only';
            item.appendChild(errorNode);
        }
        errorNode.textContent = errorText;
        item.setAttribute('aria-invalid', 'true');
        item.setAttribute('aria-errormessage', errorId);
    },
    /**
     * Size is visual-only next to the filename, so Tab and the delete
     * button never pick it up. Name the row with both, and hide the size
     * span from the accessibility tree so it is not spoken twice.
     */
    _nameUploadedFileRow: function(item, fileName, sizeText) {
        if (!item || !fileName) return;
        const label = sizeText ? (fileName + ', ' + sizeText) : fileName;
        item.setAttribute('aria-label', label);
        const size = item.querySelector('.qq-upload-size');
        if (size && sizeText) {
            size.setAttribute('aria-hidden', 'true');
        }
    },
    _formatFileName: function(name, parentWidth){
        if (name.length > 33 && parentWidth > 600) {
            return name.slice(0, 19) + '...' + name.slice(-8);
        } else if (name.length > 15 && parentWidth < 600) {
            return name.slice(0, 7) + '...' + name.slice(-7);
        }
        return name;
    },
    _isAllowedExtension: function(fileName){
        var ext = (-1 !== fileName.indexOf('.')) ? fileName.replace(/.*[.]/, '').toLowerCase() : '';
        var allowed = this._options.allowedExtensions;
        
        if (!allowed.length){return true;}        
        
        for (var i=0; i<allowed.length; i++){
            if (allowed[i].toLowerCase() == ext){ return true;}    
        }
        
        return false;
    },    
    _formatSize: function(bytes){
        var i = -1;                                    
        do {
            bytes = bytes / 1024;
            i++;  
        } while (bytes > 99);
        
        return Math.max(bytes, 0.1).toFixed(1) + ['KB', 'MB', 'GB', 'TB', 'PB', 'EB'][i];          
    }
};

qq.getUploaderTemplate = function(buttonText, fieldName = '') {
    var buttontext = buttonText.replace(/&amp;#039;/g, '\'').replace(/&amp;quot;/g, '"').replace(/&amp;/g, '&');
    var matchIdRegex = /q([0-9]+)_.+/ // Captures the QID from the following string pattern "q123_example" => "123"
    var fieldMatch = fieldName.match(matchIdRegex);
    var fieldID = fieldMatch ? fieldMatch[1] : '';
    return '<div class="qq-uploader">' +
    '<div class="qq-upload-drop-area"><span>Drop files here to upload</span></div>' +
    '<div class="qq-upload-button {buttonStyle}" aria-hidden="true">' + buttontext + '</div>' +
    '<div class="inputContainer"></div>' +
    '<label class="form-sub-label" aria-hidden="true" for="input_' + fieldID + '" id="sublabel_' + fieldID + '">{subLabel}</label>' +
    '<span style="display:none" class="multipleFileUploadLabels cancelText">{cancel}</span>' +
    '<span style="display:none" class="multipleFileUploadLabels ofText">{of}</span>' +
    '<ul class="qq-upload-list" aria-label="Uploaded files"></ul>' +
    '</div>';
}

qq.getUploadedFileTemplate = function(enableRenameUploadFile) {
    return '<li>' +
    '<span class="qq-upload-file qq-file-uploading">' +
      // Conditionally add input for editing filenames when enabled on the field
      (enableRenameUploadFile === 'Yes' ? '<input class="qq-edit-filename-selector qq-edit-filename" tabindex="0" type="text">' : '') +
    '</span>' +
    '<span class="qq-upload-spinner"></span>' +
    '<a class="qq-upload-cancel" href="#">{Cancel}</a>' +
    '<span class="qq-upload-size"></span>' +
    '<span class="qq-upload-failed-text">Failed</span>' +
      // Conditionally add edit icon button to edit the uploaded filename
      (enableRenameUploadFile === 'Yes' ? '<span class="qq-upload-edit">Edit</span>' : '') +
    '<span class="qq-upload-delete">X</span>' +
    '</li>';
}

qq.getUploaderSelectors = function() {
    return {
        // used to get elements from templates
        button: 'qq-upload-button',
        drop: 'qq-upload-drop-area',
        dropActive: 'qq-upload-drop-area-active',
        list: 'qq-upload-list',
                    
        file: 'qq-upload-file',
        fileName: 'qq-edit-filename',
        spinner: 'qq-upload-spinner',
        size: 'qq-upload-size',
        cancel: 'qq-upload-cancel',
        deleteItem: 'qq-upload-delete',
        editItem: 'qq-upload-edit',
        uploading: 'qq-file-uploading',
        
        // added to list item when upload completes
        // used in css to hide progress spinner
        success: 'qq-upload-success',
        fail: 'qq-upload-fail'
    };
}

// Creates a Thumbnail Image Blob from provided file. If a blob could not be created, return the original file
qq.createThumbnail = async function(file) {
  if (!file || !file.type.startsWith('image/')) return file;

  // Decode at reduced resolution
  const bitmap = await createImageBitmap(file, {
    resizeWidth: 50,
    resizeHeight: 50,
    resizeQuality: 'high',
  });

  // Create canvas and context
  const canvas = document.createElement('canvas');
  const ctx = canvas.getContext('2d');

  canvas.width = bitmap.width;
  canvas.height = bitmap.height;

  ctx.drawImage(bitmap, 0, 0);

  // Immediately free decoded bitmap memory after drawing to canvas
  bitmap.close();

  // Return created Image Blob from canvas
  return new Promise(resolve => canvas.toBlob(blob => {
    if (!blob) return resolve(file);
    
    return resolve(new File([blob], file.name));
  }, 'image/webp', 0.7));
}

qq.openImageLightbox = function(file) {
    const imageUrl = URL.createObjectURL(file);

    // Overlay element
    const overlay = document.createElement('div');
    overlay.className = 'qq-lightbox-overlay';
    overlay.setAttribute('role', 'presentation');

    // Dialog element
    const dialog = document.createElement('div');
    dialog.className = 'qq-lightbox-dialog';
    dialog.setAttribute('role', 'dialog');
    dialog.setAttribute('aria-modal', 'true');
    dialog.setAttribute('aria-label', 'Image preview');

    // Image element
    const img = document.createElement('img');
    img.className = 'qq-lightbox-image';
    img.src = imageUrl;
    img.alt = file.name || 'Preview image';

    // Close button
    const closeButton = document.createElement('button');
    closeButton.className = 'qq-lightbox-close';
    closeButton.type = 'button';
    closeButton.setAttribute('aria-label', 'Close image preview');

    // Attach elements to DOM
    dialog.append(img);
    overlay.append(closeButton, dialog);
    document.body.appendChild(overlay);

    function closeLightbox() {
        URL.revokeObjectURL(imageUrl);
        overlay.remove();
        document.removeEventListener('keydown', onKeyDown);
    }

    function onKeyDown(e) {
        if (e.key === 'Escape') {
            e.preventDefault();
            closeLightbox();
        }
    }

    // Event handlers
    overlay.addEventListener("click", (e) => {
        if (e.target !== img) closeLightbox();
    });

    document.addEventListener('keydown', onKeyDown);
}

/**
 * Class that creates upload widget with drag-and-drop and file list
 * @inherits qq.FileUploaderBasic
 */
qq.FileUploader = function(o){
    // call parent constructor
    qq.FileUploaderBasic.apply(this, arguments);
    
    // additional options
    qq.extend(this._options, {
        element: null,
        // if set, will be used instead of qq-upload-list in template
        listElement: null,
        subLabel:'',
        buttonText:'',
        template: qq.getUploaderTemplate(this._options.buttonText, this._options.params.field),
        // template for one item in file list
        fileTemplate: qq.getUploadedFileTemplate(this._options.enableRenameUploadFile),
        classes: qq.getUploaderSelectors()
    });
    // overwrite options with user supplied    
    qq.extend(this._options, o);   

    this._element = this._options.element;

    this._element.innerHTML = this._options.template.replace('{subLabel}', this._options.subLabel).replace('{of}', this._options.ofText).replace('{cancel}', this._options.cancelText);


    if (this._options.buttonStyle) {
        this._element.innerHTML = this._element.innerHTML.replace('{buttonStyle}', this._options.buttonStyle);
    } else {
        this._element.innerHTML = this._element.innerHTML.replace('{buttonStyle}', '');
    }
    
    this._listElement = this._options.listElement || this._find(this._element, 'list');

    this._classes = this._options.classes;
        
    this._button = this._createUploadButton(this._find(this._element, 'button'));        
    
    this._bindCancelEvent();
    this._setupDragDrop();
};

// inherit from Basic Uploader
qq.extend(qq.FileUploader.prototype, qq.FileUploaderBasic.prototype);

qq.extend(qq.FileUploader.prototype, {
    /**
     * Gets one of the elements listed in this._options.classes
     **/
    _find: function(parent, type){                                
        var element = qq.getByClass(parent, this._options.classes[type])[0];        
        if (!element){
            throw new Error('element not found ' + type);
        }
        
        return element;
    },
    _setupDragDrop: function(){
        var self = this,
            dropArea = this._find(this._element, 'drop'),
            inputEl = this._button && this._button._input;

        var dz = new qq.UploadDropZone({
            element: dropArea,
            onEnter: function(e){
                qq.addClass(dropArea, self._classes.dropActive);
                e.stopPropagation();
            },
            onLeave: function(e){
                e.stopPropagation();
            },
            onLeaveNotDescendants: function(e){
                qq.removeClass(dropArea, self._classes.dropActive);  
            },
            onDrop: function(e){
                $$(".qq-upload-drop-area").each(function(drp) {
                    drp.hide();
                });
                qq.removeClass(dropArea, self._classes.dropActive);
                if (!(inputEl && inputEl.disabled)) {
                    var files = e.dataTransfer.files;
                    self._isRealImageCheckRecursive(files, function(isErrorOccured) {
                        JotForm.corrected(inputEl);
                        if (!isErrorOccured) {
                            self._uploadFileList(files);
                        } else {
                            JotForm.errored(inputEl, "You have uploaded an invalid image file type.");
                        }
                    });
                }
            }
        });
                
        dropArea.style.display = 'none';

        qq.attach(document, 'dragenter', function(e){
            if (!dz._isValidFileDrag(e)){ return; } 
            
            dropArea.style.display = 'block';            
        });                 
        qq.attach(document, 'dragleave', function(e){
            if (!dz._isValidFileDrag(e)){ return; }            
            
            var relatedTarget = document.elementFromPoint(e.clientX, e.clientY);
            // only fire when leaving document out
            if ( ! relatedTarget || relatedTarget.nodeName == "HTML" || relatedTarget.nodeName == "FORM"){               
                dropArea.style.display = 'none';                                            
            }

            // also fire when it triggers via mouseup or cursor leaves browser window
            // pageX and pageY always returns 0 in these conditions
            if (e.pageX === 0 && e.pageY === 0) {
                dropArea.style.display = 'none';
            }
        });  
    },
    _onSubmit: function(id, fileName){
        qq.FileUploaderBasic.prototype._onSubmit.apply(this, arguments);
        this._addToList(id, fileName);  
    },
    _onProgress: function(id, fileName, loaded, total){
        qq.FileUploaderBasic.prototype._onProgress.apply(this, arguments);

        var item = this._getItemByFileId(id);
        try {
            var size = this._find(item, 'size');
            size.style.display = 'inline';
            if (this._isFileuploadv2()) {
                this._find(item, 'cancel').style = '';
            }
            
            var text; 
            if (loaded != total){
                var ofText = this._listElement.up('.form-line').down(".ofText").innerText;
                text = Math.round(loaded / total * 100) + '% '+ofText+' ' + this._formatSize(total);
            } else {
                text = this._formatSize(total);
            } 

            qq.setText(size, text);
            this._nameUploadedFileRow(item, fileName, text);
        } catch(e) {
            if (e instanceof TypeError) {
                console.error(e);
             } else {
                throw e;
             }
        }
    },
    _onComplete: async function(id, fileName, result, file){
        var self = this;
        qq.FileUploaderBasic.prototype._onComplete.apply(this, arguments);

        // mark completed
        var item = this._getItemByFileId(id);                
        qq.remove(this._find(item, 'cancel'));
        qq.remove(this._find(item, 'spinner'));
        var nameEl = this._find(item, 'uploading');
        nameEl.className = "qq-upload-file";
        
        if('message' in result) {
            item.writeAttribute('actual-filename', result.message);
            file.filename = result.message;
            window.sendMessageToJFMobile && self._addToFilesForMobile(file);
        }

        if (result.success){
            qq.addClass(item, this._classes.success);    
        } else {
            qq.addClass(item, this._classes.fail);
        }

        const formLine = item.up('.form-line');
        const qid = formLine.id.split('id_')[1];

        // Per-item SR context: extend the delete button's aria-label for
        // failed items so AT users hear which rows are the failed ones as
        // they navigate the list.
        const itemDelete = item.querySelector('.qq-upload-delete');
        if (itemDelete && !result.success) {
            itemDelete.setAttribute('aria-label', 'Delete ' + fileName + ', upload failed');
        }

        // Attach per-item error semantics for failed items: aria-invalid
        // marks the row as invalid and aria-errormessage points at a
        // visually-hidden span containing the rich reason. AT users hear
        // the reason inline with the row instead of relying on a separate
        // field-level state. The unified batch-end summary tells them to
        // "review the file list" and this is the per-row context they
        // discover when they do.
        if (!result.success) {
            const errorText = self._buildItemErrorText(result, fileName);
            self._setItemErrorState(item, id, errorText);
        }

        JotForm.runConditionForId(qid);

        typeof qq.onUploadComplete === 'function' && qq.onUploadComplete(item, id, fileName, result, qid);
        //Emre
        qq.enableSubmitButton();

        // Accumulate this batch's rows so a multi-select upload can name every
        // file in one announcement. Single / one-by-one uploads are each their
        // own batch (the current `fileName` would suffice), but a multi-file
        // batch only exposes the last file's name at batchDone, so we collect
        // them here. Reset once the batch is announced below.
        self._batchResults = self._batchResults || [];
        self._batchResults.push({ name: fileName, item: item });

        // At batch end, handle focus + a single announcement for the batch.
        const batchDone = this._filesInProgress === 0;
        if (batchDone) {
            const batch = self._batchResults;
            self._batchResults = null;

            // Read success/fail from the final row state, not the raw server
            // result: a later qq.onUploadComplete hook can reclassify the row.            
            const successes = batch.filter((r) => r.item && r.item.classList.contains(self._classes.success));
            const failures = batch.filter((r) => r.item && r.item.classList.contains(self._classes.fail));

            // Focus BEFORE announcing (order matters: moving focus in the same
            // breath after the announcement makes the SR read the focused
            // control and drop the status). On any failure, steer focus to the
            // invalid file's delete button (actionable, and covers focus lost
            // after _button.reset() on a validation failure); on a success-only
            // batch, restore focus to the browse input, but only if it was lost.
            const firstFailed = failures[0];
            const failedDelete = firstFailed && firstFailed.item.querySelector('.qq-upload-delete');
            if (failedDelete && typeof failedDelete.focus === 'function') {
                failedDelete.focus();
            } else {
                const active = document.activeElement;
                const focusIsOrphaned = !active || active === document.body;
                const browseInput = formLine && formLine.querySelector('.fileupload-input');
                if (focusIsOrphaned && browseInput && typeof browseInput.focus === 'function') {
                    browseInput.focus();
                }
            }

            // One comma-delimited utterance (commas give steadier SR pauses).
            // Successes name the new files; failures stay short (the per-item
            // reason is on the <li> via aria-errormessage). Assertive so macOS
            // VoiceOver reliably speaks it.
            const totalListed = self._listElement.querySelectorAll('li.' + self._classes.success + ':not(.file-deleted)').length;
            const parts = [];
            successes.forEach(function (r) { parts.push(r.name + ' uploaded'); });
            if (successes.length && totalListed > 1) {
                parts.push(totalListed + ' files listed');
            }
            if (failures.length === 1) {
                const errorNode = firstFailed.item.querySelector('[id^="qq-upload-error-"]');
                const reason = errorNode && errorNode.textContent.trim();
                parts.push(reason || '1 file could not be uploaded, please remove the invalid file');
            } else if (failures.length > 1) {
                parts.push(failures.length + ' files could not be uploaded, please remove the invalid files');
            }
            if (parts.length) {
                self._notify(parts.join(', '), 'high');
            }
        }
        // append the thumbnail if question theme version is v2
        var defaultFileIconPath = 'M5.6 0.399994H1.4C0.6265 0.399994 0.00699999 1.02649 0.00699999 1.79999L0 10.2C0 10.9735 0.6265 11.6 1.4 11.6H12.6C13.3735 11.6 14 10.9735 14 10.2V3.19999C14 2.42649 13.3735 1.79999 12.6 1.79999H7L5.6 0.399994Z';

        // Create reduced size thumbnail for performance
        var sourceUploadedFile = qq.uploadedFiles[fileName];
        var uploadedFile = await qq.createThumbnail(sourceUploadedFile);

        if (this._isFileuploadv2() && uploadedFile) {
            var fileReader = new FileReader();
            fileReader.readAsDataURL(uploadedFile);
            fileReader.onloadend = function () {
                var thumbnailContainer = document.createElement('div');
                var thumbnailBackground = document.createElement('div');
                thumbnailContainer.classList.add('qq-upload-img-container');
                var fileExt = uploadedFile.name.substring(uploadedFile.name.lastIndexOf('.') + 1, uploadedFile.name.length);
                var hasImageExtension = self._checkImageExtension(fileExt);
                if (hasImageExtension) {
                    thumbnailContainer.classList.add('qq-upload-img-container-image');
                    thumbnailContainer.classList.add('qq-upload-img-lightbox');
                    thumbnailContainer.setAttribute('role', 'button');
                    thumbnailContainer.setAttribute('tabindex', 0);
                    thumbnailContainer.setAttribute('aria-label', 'Open image preview for ' + fileName);
                    var thumbnail = document.createElement('img');
                    thumbnail.classList.add('qq-upload-file-thumbnail');
                    thumbnail.src = fileReader.result;
                    thumbnail.setAttribute('alt', '');
                    thumbnailContainer.append(thumbnail);

                    var openImagePreview = function(e) {
                        if (e && typeof e.preventDefault === 'function') {
                            e.preventDefault();
                        }
                        qq.openImageLightbox(sourceUploadedFile || uploadedFile);
                    };

                    thumbnailContainer.addEventListener('click', openImagePreview);
                    thumbnailContainer.addEventListener('keydown', function(e) {
                        var isEnter = e.key === 'Enter' || e.keyCode === 13;
                        var isSpace = e.key === ' ' || e.key === 'Spacebar' || e.keyCode === 32;
                        if (isEnter || isSpace) {
                            openImagePreview(e);
                        }
                    });
                } else {
                    thumbnailContainer.classList.add('qq-upload-img-container-file');
                    thumbnailBackground.classList.add('qq-upload-file-thumbnail-background');
                    thumbnailContainer.append(thumbnailBackground);
                    var fileIcon = document.createElementNS('http://www.w3.org/2000/svg', 'svg');
                    var fileIconPath = document.createElementNS('http://www.w3.org/2000/svg', 'path');
                    fileIcon.classList.add('qq-upload-file-icon');
                    fileIcon.setAttribute('viewBox', '0 0 14 12');
                    fileIcon.setAttribute('aria-hidden', 'true');
                    fileIcon.setAttribute('focusable', 'false');
                    fileIconPath.classList.add('qq-upload-file-icon-path');
                    fileIconPath.setAttribute('d', defaultFileIconPath);
                    fileIcon.append(fileIconPath);
                    thumbnailBackground.append(fileIcon);
                }
                item.insertAdjacentElement('afterbegin', thumbnailContainer);
                // Thumbnail insertion is async (FileReader) and can grow the
                // row past the height reported in the consumer onComplete.
                if (typeof JotForm !== 'undefined' && JotForm.iframeHeightCaller) {
                    JotForm.iframeHeightCaller();
                }
            }
        }
    },
    _addToList: function(id, fileName){
        var self = this;
        var cancel =  this._listElement.up('.form-line').down(".cancelText").innerText;
        var item = qq.toElement(this._options.fileTemplate.replace(/\{Cancel\}/, cancel));

        item.qqFileId = id;

        // accessibility :: make delete buttons focusable
        var deleteElement = this._find(item, 'deleteItem');
        deleteElement.setAttribute('role', 'button');
        deleteElement.setAttribute('tabindex', 0);
        deleteElement.setAttribute('aria-label', 'Delete ' + fileName);

        var fileElement = this._find(item, 'file');

        // If there is an input for editing the filename > set up input attributes and handlers
        // Only exists behind `enableRenameUploadFile` feature flag
        try {
            const fileNameElement = this._find(item, 'fileName');
            const editButtonElement = this._find(item, 'editItem');
            const fileExtensionRegex = /\.[^\/.]+$/;
            const extension = fileName.match(fileExtensionRegex)[0];
            const fileNameWithoutExtension = fileName.replace(fileExtensionRegex, '');
  
            fileNameElement.setAttribute('id', 'file-name-' + id);
            fileNameElement.setAttribute('aria-label', 'Rename ' + fileName);
            fileNameElement.value = fileNameWithoutExtension;

            editButtonElement.setAttribute('role', 'button');
            editButtonElement.setAttribute('tabindex', 0);
            editButtonElement.setAttribute('aria-label', 'Edit ' + fileName);
          
            // Prevent "Enter" from submitting the form
            qq.attach(fileElement, 'keydown', function(e) {
              if (e.key === 'Enter') {
                e.preventDefault();
                e.target.blur();
              }
            });
            
            // Select all text on input focus
            qq.attach(fileNameElement, 'focus', function selectInputText(e) {
              this.select();
            });

            // Update the filename
            qq.attach(fileNameElement, 'change', function updateFilename(e) {
              // User cleared the input > revert back to original filename
              if (!e.currentTarget.value) e.currentTarget.value = fileNameWithoutExtension;

              const id = [self._options.params.folder, self._options.params.field, fileName].join('_');
              const newFileName = e.currentTarget.value + extension;

              // Pass new filename to callback
              self._options.onEditFileName(id, newFileName);
            });

            // Focus the filename input by clicking on the edit icon button
            qq.attach(editButtonElement, 'click', function focusInput() {
              fileNameElement.focus();
            });

            // Focus the filename input by hitting the "Enter" or "Space" key on the edit icon button
            qq.attach(editButtonElement, 'keydown', function focusInput(e) {
              if (e.key === 'Enter' || e.key === ' ') {
                e.preventDefault();
                fileNameElement.focus();
              }
            });
        } catch (error) {
            // Filename not editable > just render the text
            qq.setText(fileElement, this._formatFileName(fileName, this._listElement.clientWidth));
        }
        
        this._find(item, 'size').style.display = 'none';

        qq.attach(deleteElement, 'click', function() {
            self._deleteFromList(item, fileName);
        });
        // Support Space and Enter (also Caps+Space on Mac, which produces ' ')
        // Use keydown rather than the deprecated keypress so modifier combos reach us reliably
        qq.attach(deleteElement, 'keydown', function(e) {
            var isEnter = e.key === 'Enter' || e.keyCode === 13;
            var isSpace = e.key === ' ' || e.key === 'Spacebar' || e.keyCode === 32;
            if (isEnter || isSpace) {
                e.preventDefault();
                self._deleteFromList(item, fileName);
            }
        });

        if (this._isFileuploadv2()) {
            this._listElement.insertAdjacentElement('afterbegin', item);
            this._find(item, 'cancel').style.paddingRight = "10px";
            // bugfix: 5208314, newSACL UI problem, it is not a focusable element
            // item.focus();
        } else {
            this._listElement.appendChild(item);
        }

        if (window.JotForm && JotForm.handleIFrameHeight) {
            JotForm.handleIFrameHeight();
        }
    },
    _getQid: function() {
        var id = this._element.up('.form-line').id.split('id_')[1];
        if(id !== 0 && !id) {
            return;
        }
        return 'q' + id;
    },
    _addToFilesForMobile: function(file) {
        var qid = this._getQid();
        if(!qid) {
            return;
        }

        if(!window.filesForMobile) {
            window.filesForMobile = {};
        }

        window.filesForMobile[qid]
            ? window.filesForMobile[qid].push(file)
            : window.filesForMobile[qid] = [file];
    },
    _deleteFromFilesForMobile: function(fileNameToDelete) {
        var qid = this._getQid();
        if(!qid) {
            return;
        }

        var isDeleted = false;
        var fileArray = window.filesForMobile[qid];

        fileArray.forEach(function(f, index) {
            if (f && f.filename === fileNameToDelete && !isDeleted) {
                fileArray.splice(index, 1);
                isDeleted = true;
            }
        })
    },
    /**
     * @param {HTMLLIElement} item
     * @param {string} fileName
     */
    _deleteFromList: function(item, fileName){
        var self = this;
        var opts = this._options;
        /** @type {HTMLElement} */
        var list = this._listElement;
        const formLine = item.closest('.form-line');

        const currentIndex = Array.from(list.children).indexOf(item);
        const nextItem = currentIndex !== -1 && list.children[currentIndex + 1];

        /** @type {string} */
        var qid = formLine && formLine.id.split('id_')[1];
        var failed = item.className.indexOf('fail') >= 0;

        if (item.readAttribute('actual-filename')) fileName = item.readAttribute('actual-filename');

        if (('JotForm' in window) && !item.hasAttribute('waiting')) {
            var itemParent = item.parentElement;
            new Ajax.Jsonp(JotForm.uploadServerURL || JotForm.server, {
                parameters: {
                    action: 'removeTempUpload',
                    tempFolder: opts.params.folder,
                    field: opts.params.field,
                    fileName: fileName,
                    isFailed: failed,
                    time: new Date().toISOString()
                },
                evalJSON: 'force',
                onComplete: function(t) {
                    item.removeAttribute('waiting');
                    t = t.responseJSON || t;
                    var deleted = false;
                    if (t.success) {
                        JotForm.removeFile({
                            fileElement: item,
                            fileName: fileName,
                            hiddenTempUploadInput: $([opts.params.folder, opts.params.field, fileName].join('_'))
                        });

                        // Remove file from qq stored state
                        delete qq.uploadedFiles[fileName];

                        typeof opts.onDelete === 'function' && opts.onDelete(opts.params.folder, opts.params.field, fileName);
                        typeof qq.onDelete === 'function' && qq.onDelete(qid, opts.params.folder, opts.params.field, fileName);
                        deleted = true;
                    } else {
                        JotForm.errored(item, t.error || 'Something went wrong! Please try again later.');
                    }

                    // fire change event -> cardForm needs change event to validate card
                    if (itemParent) {
                        itemParent.dispatchEvent(new Event('change', { bubbles: true }));
                    }

                    // Only move focus on successful deletion. On failure
                    // the <li> stays in the DOM and the delete button the
                    // user just activated is still focusable, so leaving
                    // focus there lets them retry without losing context.
                    if (deleted) {
                        var nextDelete = nextItem && nextItem.querySelector && nextItem.querySelector('.qq-upload-delete');
                        var remainingItems = list.querySelectorAll('li:not(.file-deleted)');
                        var lastRemaining = remainingItems && remainingItems[remainingItems.length - 1];
                        var prevDelete = lastRemaining && lastRemaining !== item && lastRemaining.querySelector && lastRemaining.querySelector('.qq-upload-delete');
                        var input = formLine && formLine.querySelector('.fileupload-input');
                        var focusTarget = nextDelete || prevDelete || input;
                        if (focusTarget && typeof focusTarget.focus === 'function') {
                            focusTarget.focus();
                        }
                    }

                    // Both assertive: macOS VoiceOver drops polite live-region
                    // updates, and these are discrete, serialized actions.
                    if (deleted) {
                        self._notify(fileName + ' deleted', 'high');
                    } else {
                        self._notify(fileName + ' deletion failed', 'high');
                    }
                }
            });
            item.setAttribute('waiting', true);
        } 
    },
    _getItemByFileId: function(id){
        var item = this._listElement.firstChild;        
        
        // there can't be txt nodes in dynamically created list
        // and we can  use nextSibling
        while (item){            
            if (item.qqFileId == id){ return item; }            
            item = item.nextSibling;
        }          
    },
    /**
     * delegate click event for cancel link 
     **/
    _bindCancelEvent: function(){
        var self = this,
            list = this._listElement;            
        
        qq.attach(list, 'click', function(e){           
            e = e || window.event;
            var target = e.target || e.srcElement;
            
            if (qq.hasClass(target, self._classes.cancel)){                
                qq.preventDefault(e);
               
                var item = target.parentNode;
                self._handler.cancel(item.qqFileId);
                qq.remove(item);
            }
        });
    }    
});
    
qq.UploadDropZone = function(o){
    this._options = {
        element: null,  
        onEnter: function(e){},
        onLeave: function(e){},  
        // is not fired when leaving element by hovering descendants   
        onLeaveNotDescendants: function(e){},   
        onDrop: function(e){}                       
    };
    qq.extend(this._options, o); 
    
    this._element = this._options.element;
    
    this._disableDropOutside();
    this._attachEvents();   
};

qq.UploadDropZone.prototype = {
    _disableDropOutside: function(e){
        // run only once for all instances
        if (!qq.UploadDropZone.dropOutsideDisabled ){

            qq.attach(document, 'dragover', function(e){
                if (e.dataTransfer){
                    e.dataTransfer.dropEffect = 'none';
                    e.preventDefault(); 
                }           
            });
            
            qq.UploadDropZone.dropOutsideDisabled = true; 
        }        
    },
    _attachEvents: function(){
        var self = this;              
                  
        qq.attach(self._element, 'dragover', function(e){
            if (!self._isValidFileDrag(e)){ return; }
            
            var effect = e.dataTransfer.effectAllowed;
            if (effect == 'move' || effect == 'linkMove'){
                e.dataTransfer.dropEffect = 'move'; // for FF (only move allowed)    
            } else {                    
                e.dataTransfer.dropEffect = 'copy'; // for Chrome
            }
                                                     
            e.stopPropagation();
            e.preventDefault();                                                                    
        });
        
        qq.attach(self._element, 'dragenter', function(e){
            if (!self._isValidFileDrag(e)){ return; }
                        
            self._options.onEnter(e);
        });
        
        qq.attach(self._element, 'dragleave', function(e){
            if (!self._isValidFileDrag(e)) { return; }
            
            self._options.onLeave(e);
            
            var relatedTarget = document.elementFromPoint(e.clientX, e.clientY);                      
            // do not fire when moving a mouse over a descendant
            if (qq.contains(this, relatedTarget)) { return; }
                        
            self._options.onLeaveNotDescendants(e); 
        });
                
        qq.attach(self._element, 'drop', function(e){
            if (!self._isValidFileDrag(e)) { return; }
            
            e.preventDefault();
            self._options.onDrop(e);
        });          
    },
    _isValidFileDrag: function(e){
        var dt = e.dataTransfer,
            // do not check dt.types.contains in webkit, because it crashes safari 4            
            isWebkit = navigator.userAgent.indexOf("AppleWebKit") > -1;                        

        // Sentry #1542177212
        var isIE11atWin81 = navigator.userAgent.indexOf("NT 6.3; WOW64; Trident/7.0") > -1;
        var isIE11atWin7 = navigator.userAgent.indexOf("NT 6.1; WOW64; Trident/7.0") > -1;
        // dt.effectAllowed is none in Safari 5
        // dt.types.contains check is for firefox            
        return dt && (!isIE11atWin7 && !isIE11atWin81 && dt.effectAllowed != 'none') && 
            (dt.files || (!isWebkit && !isIE11atWin81 && !isIE11atWin7 && dt.types.contains && dt.types.contains('Files')));
        
    }        
}; 

qq.UploadButton = function(o){
    this._options = {
        element: null,  
        // if set to true adds multiple attribute to file input      
        multiple: false,
        // name attribute of file input
        name: 'file',
        onChange: function(input){},
        hoverClass: 'qq-upload-button-hover',
        focusClass: 'qq-upload-button-focus'                       
    };
    
    qq.extend(this._options, o);
  
    /** @type {HTMLElement} */
    this._element = this._options.element;
    
    // make button suitable container for input
    qq.css(this._element, {
        position: 'relative',
        overflow: 'hidden',
        // Make sure browse button is in the right side
        // in Internet Explorer
        direction: 'ltr'
    });   
    
    this._input = this._createInput();
};

function triggerKeyPress(e) {
    if (e.keyCode === 32 || e.keyCode === 13) {
        var input = e.target.querySelector('input');
        if(input) input.click();
    }
}

function triggerInputClick(e) {
    var input = e.target.querySelector('input');
    if(input) input.click();
}

qq.UploadButton.prototype = {
    /* returns file input element */    
    getInput: function(){
        return this._input;
    },
    /* cleans/recreates the file input */
    reset: function(){
        if (this._input.parentNode){
            qq.remove(this._input);    
        }
        
        qq.removeClass(this._element, this._options.focusClass);
        this._input = this._createInput();
    },
    _createInput: function(){
        var input = document.createElement("input");
        
        if (this._options.multiple){
            input.setAttribute("multiple", "multiple");
        }
        const formLine = this._element.up('.form-line');
        const isRequired = formLine.classList.contains('jf-required');
        var qid = this._element.up('.form-line').id.split('id_')[1];
        input.addClassName("fileupload-input");
        input.setAttribute("id", "input_"+qid);
        input.setAttribute("type", "file");
        input.setAttribute("name", this._options.name);
        
        var inputContainer = this._element.up().down('.inputContainer');
        const uploaderRoot = this._element.up('.qq-uploader');

        // Cardform renders its own visible browse control outside this uploader,
        // so the naming below is scoped to the classic layout and never consumes
        // that control's text.
        const isCardform = window.FORM_MODE === 'cardform';
        const cardformButton = isCardform ? formLine.querySelector('.jfUpload-button') : null;
        const uploadButton = this._element.up().down('.qq-upload-button') || formLine.querySelector('.qq-upload-button');
        const buttonTextStr = (uploadButton && uploadButton.textContent && uploadButton.textContent.trim())
            || 'Browse Files';

        inputContainer.update(input);

        if (!isCardform) {
            // The input is the upload trigger, so it is named after the visible
            // browse action and announces it on focus. aria-label also wins over
            // every <label for> here, keeping the name stable across AT.
            input.setAttribute('aria-label', buttonTextStr);

            // Field context belongs to the group, not to the trigger's name: the
            // question label names the uploader as a whole, matching the grouping
            // already used by appointment and address fields.
            const questionLabelId = `label_${qid}`;
            const questionLabel = document.getElementById(questionLabelId);
            if (uploaderRoot && questionLabel && questionLabel.textContent.trim()) {
                uploaderRoot.setAttribute('role', 'group');
                uploaderRoot.setAttribute('aria-labelledby', questionLabelId);
            }
        } else if (cardformButton && cardformButton.tagName === 'BUTTON') {
            // Cardform's browse control is a real button driving this input, so
            // the input leaves the tree rather than becoming a second stop named
            // the same as that button. Older label markup keeps its own naming.
            input.setAttribute('aria-hidden', 'true');
            input.setAttribute('tabindex', '-1');
        }

        // The styled browse text duplicates the trigger's name, so it stays out
        // of the accessibility tree instead of being separately navigable.
        if (uploadButton && uploadButton.classList.contains('qq-upload-button')) {
            uploadButton.setAttribute('aria-hidden', 'true');
        }

        // The description is resolved from a stable id rather than DOM position.
        const subLabelEl = document.getElementById(`sublabel_${qid}`)
            || (uploaderRoot && uploaderRoot.querySelector('.form-sub-label'));
        if (subLabelEl && subLabelEl.textContent.trim()) {
            subLabelEl.removeAttribute('aria-hidden');
            if (!subLabelEl.id) { subLabelEl.id = `sublabel_${qid}`; }
            input.setAttribute('aria-describedby', subLabelEl.id);
        }
        if (isRequired) {
            input.setAttribute('aria-required', 'true');
        }
        if (window.FORM_MODE === 'cardform') {
            var uploadButtonView = this._element.up('.jfCard').down('.jfUpload-button');
            // A <button> already turns Enter and Space into a click, which
            // JotForm.initMultipleUploads listens for, so keying off it here too
            // would open the picker twice. The keypress handler stays for the
            // older <label> markup, which is not activated by the keyboard at all.
            if (uploadButtonView && uploadButtonView.tagName !== 'BUTTON') {
                uploadButtonView.addEventListener('keypress', function (e) {
                    if ( e.keyCode === 13 || e.keyCode === 32 ) {
                        input.click();
                    }
                });
            }
        }
        function eventHack(eventName) {
            var event = document.createEvent('HTMLEvents');
            event.initEvent(eventName, true, true);
            inputContainer.dispatchEvent(event);
        }

        var self = this;
        
        function isUploaderInvisible() {
            return self._element.getWidth() === 0 && self._element.getHeight() === 0;
        }

        function alignButtons(covering, covered, cb) {
            var OFFSET_COVERAGE = 10;
            var width = (covered.getWidth() + OFFSET_COVERAGE) + "px";
            var height = (covered.getHeight() + OFFSET_COVERAGE) + "px";
            var left = (covered.offsetLeft - OFFSET_COVERAGE / 2) + "px";
            var top = (covered.offsetTop - OFFSET_COVERAGE / 2) + "px";

            if (cb && typeof cb === 'function') cb();
        }

        function alignButtonsAndAddListener(cb) {
            var uploadButtonEl

            if(window.FORM_MODE === 'cardform') {
                if(document.querySelector('.isVisible .qq-upload-button') === self._element) {
                    uploadButtonEl =  document.querySelector('.isVisible .jfUpload-button');
                }
            } else {
                uploadButtonEl = self._element;
            }

            if (!uploadButtonEl) return;

            alignButtons(inputContainer, uploadButtonEl, cb);
        
            window.addEventListener('resize', function(){ 
                alignButtons(inputContainer, uploadButtonEl); 
            });
        }

        var alignInterval = setInterval(function() {
            if(isUploaderInvisible()) return;

            alignButtonsAndAddListener(function() {
                clearInterval(alignInterval);
            });
            
        }, 250);

        qq.attach(input, 'change', function(){
            self._options.onChange(input);
        });
                
        qq.attach(input, 'mouseover', function(){
            qq.addClass(self._element, self._options.hoverClass);
        });
        qq.attach(input, 'mouseout', function(){
            qq.removeClass(self._element, self._options.hoverClass);
        });
        qq.attach(input, 'focus', function(){
            qq.addClass(self._element, self._options.focusClass);
            eventHack('focus');
        });
        qq.attach(input, 'blur', function(){
            qq.removeClass(self._element, self._options.focusClass);
        });
        qq.attach(input, 'cancel', function(){
            eventHack('blur');
        });

        // IE and Opera, unfortunately have 2 tab stops on file input
        // which is unacceptable in our case, disable keyboard access
        if (window.attachEvent){
            // it is IE or Opera
            input.setAttribute('tabIndex', "-1");
        }

        return input;            
    }        
};

/**
 * Class for uploading files, uploading itself is handled by child classes
 */
qq.UploadHandlerAbstract = function(o){
    this._options = {
        debug: false,
        action: '',
        // maximum number of concurrent uploads        
        maxConnections: 999,
        onProgress: function(id, fileName, loaded, total){},
        onComplete: function(id, fileName, response){},
        onCancel: function(id, fileName){}
    };
    qq.extend(this._options, o);    
    
    this._queue = [];
    // params for files in queue
    this._params = [];
};
qq.UploadHandlerAbstract.prototype = {
    log: function(str){        
        if (this._options.debug && window.console){ console.log('[uploader] ' + str); }        
    },
    /**
     * Adds file or file input to the queue
     * @returns id
     **/    
    add: function(file){},
    /**
     * Sends the file identified by id and additional query params to the server
     */
    upload: function(id, params){
        var len = this._queue.push(id);

        var copy = {};        
        qq.extend(copy, params);
        this._params[id] = copy;        
                
        // if too many active uploads, wait...
        if (len <= this._options.maxConnections){               
            this._upload(id, this._params[id]);
        }
    },
    /**
     * Cancels file upload by id
     */
    cancel: function(id){
        this._cancel(id);
        this._dequeue(id);
    },
    /**
     * Cancells all uploads
     */
    cancelAll: function(){
        for (var i=0; i<this._queue.length; i++){
            this._cancel(this._queue[i]);
        }
        this._queue = [];
    },
    /**
     * Returns name of the file identified by id
     */
    getName: function(id){},
    /**
     * Returns size of the file identified by id
     */          
    getSize: function(id){},
    /**
     * Returns id of files being uploaded or
     * waiting for their turn
     */
    getQueue: function(){
        return this._queue;
    },
    /**
     * Actual upload method
     */
    _upload: function(id){},
    /**
     * Actual cancel method
     */
    _cancel: function(id){},     
    /**
     * Removes element from queue, starts upload of next
     */
    _dequeue: function(id){
        var i = qq.indexOf(this._queue, id);
        this._queue.splice(i, 1);
                
        var max = this._options.maxConnections;
        
        if (this._queue.length >= max){
            var nextId = this._queue[max-1];
            this._upload(nextId, this._params[nextId]);
        }
    }        
};

/**
 * Class for uploading files using form and iframe
 * @inherits qq.UploadHandlerAbstract
 */
qq.UploadHandlerForm = function(o){
    qq.UploadHandlerAbstract.apply(this, arguments);
       
    this._inputs = {};
};
// @inherits qq.UploadHandlerAbstract
qq.extend(qq.UploadHandlerForm.prototype, qq.UploadHandlerAbstract.prototype);

qq.extend(qq.UploadHandlerForm.prototype, {
    add: function(fileInput){
        fileInput.setAttribute('name', 'qqfile');
        var id = 'qq-upload-handler-iframe' + qq.getUniqueId();       
        
        this._inputs[id] = fileInput;
        
        // remove file input from DOM
        if (fileInput.parentNode){
            qq.remove(fileInput);
        }
                
        return id;
    },
    getName: function(id){
        // get input value and remove path to normalize
        return this._inputs[id].value.replace(/.*(\/|\\)/, "");
    },    
    _cancel: function(id){
        this._options.onCancel(id, this.getName(id));
        
        delete this._inputs[id];        

        var iframe = document.getElementById(id);
        if (iframe){
            // to cancel request set src to something else
            // we use src="javascript:false;" because it doesn't
            // trigger ie6 prompt on https
            iframe.setAttribute('src', 'javascript:false;');

            qq.remove(iframe);
        }
    },     
    _upload: function(id, params){                        
        var input = this._inputs[id];
        
        if (!input){
            throw new Error('file with passed id was not added, or already uploaded or cancelled');
        }                

        var fileName = this.getName(id);
                
        var iframe = this._createIframe(id);
        var form = this._createForm(iframe, params);
        form.appendChild(input);
        var self = this;
        this._attachLoadEvent(iframe, function(){                                 
            self.log('iframe loaded');
            
            var response = self._getIframeContentJSON(iframe);

            self._options.onComplete(id, fileName, response);
            self._dequeue(id);
            
            delete self._inputs[id];
            // timeout added to fix busy state in FF3.6
            setTimeout(function(){
                qq.remove(iframe);
            }, 1);
        });

        form.submit();        
        qq.remove(form);        
        
        return id;
    }, 
    _attachLoadEvent: function(iframe, callback){
        qq.attach(iframe, 'load', function(){
            // when we remove iframe from dom
            // the request stops, but in IE load
            // event fires
            if (!iframe.parentNode){
                return;
            }
            try{
                // fixing Opera 10.53
                if (iframe.contentDocument &&
                    iframe.contentDocument.body &&
                    iframe.contentDocument.body.innerHTML == "false"){
                    // In Opera event is fired second time
                    // when body.innerHTML changed from false
                    // to server response approx. after 1 sec
                    // when we upload file with iframe
                    return;
                }                
            }catch(e){}

            callback();
        });
    },
    /**
     * Returns json object received by iframe from server.
     */
    _getIframeContentJSON: function(iframe){
        try{
            // iframe.contentWindow.document - for IE<7
            var doc = iframe.contentDocument ? iframe.contentDocument: iframe.contentWindow.document,
                response;
            
            this.log("converting iframe's innerHTML to JSON");
            this.log("innerHTML = " + doc.body.innerHTML);
                            
            try {
                response = eval("(" + doc.body.innerHTML + ")");
            } catch(err){
                response = {};
            }        
        }catch(e){
            response = {success:true};
        }

        return response;
    },
    /**
     * Creates iframe with unique name
     */
    _createIframe: function(id){
        // We can't use following code as the name attribute
        // won't be properly registered in IE6, and new window
        // on form submit will open
        // var iframe = document.createElement('iframe');
        // iframe.setAttribute('name', id);

        var iframe = qq.toElement('<iframe src="javascript:false;" name="' + id + '" />');
        // src="javascript:false;" removes ie6 prompt on https

        iframe.setAttribute('id', id);

        iframe.style.display = 'none';
        document.body.appendChild(iframe);

        return iframe;
    },
    /**
     * Creates form, that will be submitted to iframe
     */
    _createForm: function(iframe, params){
        // We can't use the following code in IE6
        // var form = document.createElement('form');
        // form.setAttribute('method', 'post');
        // form.setAttribute('enctype', 'multipart/form-data');
        // Because in this case file won't be attached to request
        var form = qq.toElement('<form method="post" enctype="multipart/form-data"></form>');

        var queryString = qq.obj2url(params, this._options.action);

        form.setAttribute('action', queryString);
        form.setAttribute('target', iframe.name);
        form.style.display = 'none';
        document.body.appendChild(form);

        return form;
    }
});

/**
 * Class for uploading files using xhr
 * @inherits qq.UploadHandlerAbstract
 */
qq.UploadHandlerXhr = function(o){
    qq.UploadHandlerAbstract.apply(this, arguments);

    this._files = [];
    this._xhrs = [];
    
    // current loaded size in bytes for each file 
    this._loaded = [];
};

// static method
qq.UploadHandlerXhr.isSupported = function(){
    var input = document.createElement('input');
    input.type = 'file';        
    
    return (
        'multiple' in input &&
        typeof File != "undefined" &&
        typeof (new XMLHttpRequest()).upload != "undefined" );       
};

// @inherits qq.UploadHandlerAbstract
qq.extend(qq.UploadHandlerXhr.prototype, qq.UploadHandlerAbstract.prototype);

qq.extend(qq.UploadHandlerXhr.prototype, {
    /**
     * Adds file to the queue
     * Returns id to use with upload, cancel
     **/    
    add: function(file){
        if (!(file instanceof File)){
            throw new Error('Passed obj in not a File (in qq.UploadHandlerXhr)');
        }
        
        typeof qq.onUploadAdd === 'function' && qq.onUploadAdd(file, this._files);

        return this._files.push(file) - 1;
    },
    getName: function(id){
        var file = this._files[id];
        // fix missing name in Safari 4
       //Emre: to prevent file name problem in firefox7 (47183)
        var name = file.fileName !== null ? file.fileName : file.name;   
        name = name ? name : file.name; 
        return name;
        
    },
    getSize: function(id){
        var file = this._files[id];
        return file.fileSize ? file.fileSize : file.size;
    },    
    /**
     * Returns uploaded bytes for file identified by id 
     */    
    getLoaded: function(id){
        return this._loaded[id] || 0; 
    },
    /**
     * Sends the file identified by id and additional query params to the server
     * @param {Object} params name-value string pairs
     */    
    _upload: function(id, params){
        var file = this._files[id],
            name = this.getName(id),
            size = this.getSize(id);
                
        this._loaded[id] = 0;
                                
        var xhr = (this._xhrs[id] = new XMLHttpRequest());
        this._xhrs[id].file = file;
        var self = this;
        
        xhr.upload.onprogress = function(e){
            if (e.lengthComputable){
                self._loaded[id] = e.loaded;
                self._options.onProgress(id, name, e.loaded, e.total);
            }
        };

        xhr.onreadystatechange = function(){            
            if (xhr.readyState == 4){
                self._onComplete(id, xhr);
            }
        };

        // build query string
        params = params || {};
        // escape from problematic characters in file name (Bugfix #1707858)
        params.qqfile = name.replace(/%|\\/g, '');
        // params.qqfileSize = size;
        var queryString = qq.obj2url(params, this._options.action);
        xhr.open("POST", queryString, true);
        xhr.withCredentials = true;
        xhr.setRequestHeader("X-Requested-With", "XMLHttpRequest");
        xhr.setRequestHeader("X-File-Name", encodeURIComponent(name));
        xhr.setRequestHeader("Content-Type", "application/octet-stream");
        xhr.send(file);
        
    },
    _onComplete: function(id, xhr){
        // the request was aborted/cancelled
        if (!this._files[id]) { return; }
        
        var name = this.getName(id);
        var size = this.getSize(id);
        
        this._options.onProgress(id, name, size, size);
        
        if (xhr.status == 200){
            this.log("responseText = " + xhr.responseText);
            var response;

            try {
                response = eval("(" + xhr.responseText + ")");
            } catch(err){
                response = {};
            }
            this._options.onComplete(id, name, response, this._xhrs[id].file);
                        
        } else {                   
            this._options.onComplete(id, name, {error: JotForm.texts.multipleFileUploads_uploadFailed}, this._xhrs[id].file);
        }
                
        this._files[id] = null;
        this._xhrs[id] = null;    
        this._dequeue(id);                    
    },
    _cancel: function(id){
        this._options.onCancel(id, this.getName(id));
        
        this._files[id] = null;
        
        if (this._xhrs[id]){
            this._xhrs[id].abort();
            this._xhrs[id] = null;                                   
        }
        // enable submit button.
        setTimeout(function(){
        	qq.enableSubmitButton();
        }, 100);
    }
});
